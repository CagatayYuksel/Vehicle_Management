import json
import math
import os
import secrets
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, flash, abort, session
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash
import pyodbc

from eposta import eposta_gonder

app = Flask(__name__)


def gizli_anahtar():
    """Oturum cerezini imzalar. Repoya yazilmaz: ortam degiskeni, yoksa instance/ altinda bir kez uretilir.
    Kalici olmasi, "beni hatirla" cerezinin uygulama yeniden baslayinca da gecerli kalmasini saglar."""
    if os.environ.get("FILO_SECRET_KEY"):
        return os.environ["FILO_SECRET_KEY"]
    os.makedirs(app.instance_path, exist_ok=True)
    yol = os.path.join(app.instance_path, "gizli_anahtar")
    try:
        with open(yol, "x", encoding="ascii") as dosya:
            dosya.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    with open(yol, encoding="ascii") as dosya:
        return dosya.read().strip()


app.secret_key = gizli_anahtar()
# Baska sitelerden gonderilen formlarda oturum cerezi gitmez
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# "Beni hatirla" isaretlenirse oturum bu sure boyunca saklanir
app.permanent_session_lifetime = timedelta(days=30)
# E-postadaki baglanti istekten degil buradan kurulur (sahte Host basligi baglantiyi yonlendiremesin)
PORT = int(os.environ.get("PORT", "5000"))
SITE_ADRESI = os.environ.get("FILO_SITE_ADRESI", f"http://127.0.0.1:{PORT}")
SIFIRLAMA_SURESI = 3600   # saniye

YAKITLAR = ["Benzin", "Dizel", "Hibrit", "Elektrik"]
VITESLER = ["Manuel", "Otomatik"]
DURUMLAR = ["AVAILABLE", "RENTED", "MAINTENANCE"]


def baglan():
    return pyodbc.connect(
        "DRIVER={ODBC Driver 18 for SQL Server};"
        "SERVER=localhost;"
        "DATABASE=Vehicle_management;"
        "Trusted_connection=yes;"
        "TrustServerCertificate=yes"
    )


def sorgula(sql, parametreler=()):
    """SELECT calistirir, satirlari dondurur."""
    conn = baglan()
    try:
        cursor = conn.cursor()
        cursor.execute(sql, parametreler)
        return cursor.fetchall()
    finally:
        conn.close()


def calistir(sql, parametreler=()):
    """INSERT, UPDATE, DELETE calistirir. commit olmazsa degisiklik kaydedilmez."""
    conn = baglan()
    try:
        cursor = conn.cursor()
        cursor.execute(sql, parametreler)
        conn.commit()
    finally:
        conn.close()


def arac_bul(arac_id):
    satirlar = sorgula("SELECT * FROM Vehicles WHERE id = ?", (arac_id,))
    if not satirlar:
        abort(404)
    return satirlar[0]


def form_degerleri():
    """Formdan gelen alanlari tablo sutun sirasiyla dondurur."""
    f = request.form
    return (
        f["plate"].strip().upper(),
        int(f["model_id"]),
        int(f["category_id"]),
        int(f["model_year"]),
        f["fuel_type"],
        f["transmission"],
        int(f["current_km"]),
        float(f["daily_price"]),
        f["status"],
    )


def form_sayfasi(baslik, arac):
    modeller = sorgula("""
        SELECT m.id, b.name + ' ' + m.name AS ad
        FROM VehicleModels m
        JOIN VehicleBrands b ON b.id = m.brand_id
        ORDER BY ad
    """)
    kategoriler = sorgula("SELECT id, name FROM VehicleCategories ORDER BY sort_order")
    return render_template("arac_form.html", baslik=baslik, arac=arac, modeller=modeller,
                           kategoriler=kategoriler,
                           yakitlar=YAKITLAR, vitesler=VITESLER, durumlar=DURUMLAR)


GIRISSIZ_SAYFALAR = ("giris", "kayit", "static", "kirala", "sifremi_unuttum", "sifre_sifirla")
# Musteri hesabi YALNIZCA bunlari acabilir; listede olmayan her sayfa ona kapalidir.
MUSTERI_SAYFALARI = GIRISSIZ_SAYFALAR + ("cikis", "hesabim", "hesabim_iptal")


def oturum_gecerli_mi():
    """Ayni hesaba baska yerden giris yapilinca veritabanindaki anahtar degisir."""
    satirlar = sorgula("SELECT session_token, is_active FROM Users WHERE id = ?", (session["kullanici_id"],))
    return bool(satirlar and satirlar[0].is_active and session.get("oturum")
                and satirlar[0].session_token == session["oturum"])


# Her istekten once calisir: giris ve yetki kontrolu.
@app.before_request
def giris_kontrolu():
    if request.endpoint == "static":
        return
    if "kullanici_id" in session and not oturum_gecerli_mi():
        session.clear()
        flash("Oturumunuz kapandı: hesabınıza başka bir yerden giriş yapıldı ya da şifre değişti.", "danger")
        return redirect(url_for("giris"))
    if "kullanici_id" not in session:
        if request.endpoint == "ana_sayfa":
            return redirect(url_for("kirala"))
        if request.endpoint not in GIRISSIZ_SAYFALAR:
            return redirect(url_for("giris"))
    elif session.get("musteri_id"):
        if request.endpoint == "ana_sayfa":
            return redirect(url_for("hesabim"))
        if request.endpoint not in MUSTERI_SAYFALARI:
            abort(403)


def yetkili_gerekli(fonksiyon):
    """Ekleme, duzenleme, silme yalnizca is_staff kullanicilara aciktir."""
    @wraps(fonksiyon)
    def kontrol(*args, **kwargs):
        if not session.get("yetkili"):
            abort(403)
        return fonksiyon(*args, **kwargs)
    return kontrol


GIRIS_TURLERI = {"bireysel": "Bireysel", "kurumsal": "Kurumsal", "personel": "Personel"}


@app.route('/giris', methods=["GET", "POST"])
def giris():
    tur = request.values.get("tip", "bireysel")
    if tur not in GIRIS_TURLERI:
        tur = "bireysel"
    if request.method == "POST":
        satirlar = sorgula(
            "SELECT u.id, u.username, u.password_hash, u.is_staff, u.customer_id, u.first_name, u.last_name, "
            "c.customer_type, c.company_name "
            "FROM Users u LEFT JOIN Customers c ON c.id = u.customer_id "
            "WHERE u.username = ? AND u.is_active = 1",
            (request.form.get("username", "").strip(),))
        kullanici = satirlar[0] if satirlar else None
        # Sifre duz saklanmaz; girilen sifre, kayitli hash ile karsilastirilir.
        if kullanici and kullanici.password_hash and check_password_hash(
                kullanici.password_hash, request.form.get("password", "")):
            # Hangi sekmeye ait oldugu ancak sifre dogrulandiktan sonra soylenir
            gercek = {"INDIVIDUAL": "bireysel", "CORPORATE": "kurumsal"}.get(kullanici.customer_type, "personel")
            if gercek != tur:
                flash(f"Bu hesap {GIRIS_TURLERI[gercek]} girişine ait. O sekmeden giriş yapın.", "danger")
                return render_template("giris.html", tur=gercek, turler=GIRIS_TURLERI)
            donus = session.get("donus")   # girissiz yapilan arac aramasi
            oturum_ac(kullanici, hatirla=bool(request.form.get("hatirla")))
            if kullanici.customer_id:
                return redirect(donus or url_for("hesabim"))
            return redirect(url_for("ana_sayfa"))
        flash("Kullanıcı adı veya şifre hatalı.", "danger")
    return render_template("giris.html", tur=tur, turler=GIRIS_TURLERI)


def oturum_ac(kullanici, hatirla=False):
    session.clear()
    session.permanent = hatirla
    # Yeni anahtar eski oturumlari gecersiz kilar: hesap ayni anda tek yerde acik kalir
    session["oturum"] = secrets.token_hex(16)
    calistir("UPDATE Users SET session_token = ? WHERE id = ?", (session["oturum"], kullanici.id))
    session["kullanici_id"] = kullanici.id
    if kullanici.customer_id:   # musteri hesabi: personel yetkisi olamaz
        session["musteri_id"] = kullanici.customer_id
        session["kullanici_adi"] = kullanici.company_name or f"{kullanici.first_name} {kullanici.last_name}"
        session["yetkili"] = False
    else:
        session["kullanici_adi"] = kullanici.username
        session["yetkili"] = bool(kullanici.is_staff)


def sifre_hatasi(sifre, tekrar):
    if len(sifre) < 8:
        return "Şifre en az 8 karakter olmalı."
    if sifre != tekrar:
        return "Şifreler aynı değil."
    return None


def sifirlama_imzasi():
    return URLSafeTimedSerializer(app.secret_key, salt="sifre-sifirlama")


@app.route('/sifremi-unuttum', methods=["GET", "POST"])
def sifremi_unuttum():
    if request.method == "POST":
        eposta = request.form.get("email", "").strip()
        satirlar = sorgula("SELECT id, email, password_hash FROM Users WHERE email = ? AND is_active = 1", (eposta,))
        if satirlar:
            k = satirlar[0]
            # Imzaya eski hash'in sonu girer: sifre degisince baglanti bir daha kullanilamaz
            anahtar = sifirlama_imzasi().dumps([k.id, (k.password_hash or "")[-16:]])
            baglanti = SITE_ADRESI + url_for("sifre_sifirla", anahtar=anahtar)
            eposta_gonder(app.instance_path, k.email, "Şifre sıfırlama",
                          f"Şifrenizi yenilemek için bağlantı (1 saat geçerli):\n{baglanti}\n\n"
                          "Bu isteği siz yapmadıysanız bu iletiyi yok sayın.")
        # Hesap olsun olmasin ayni yanit: kimin kayitli oldugu anlasilmasin
        flash("Bu adrese kayıtlı bir hesap varsa şifre sıfırlama bağlantısı gönderildi.", "success")
        return redirect(url_for("giris"))
    return render_template("sifremi_unuttum.html")


@app.route('/sifre-sifirla/<anahtar>', methods=["GET", "POST"])
def sifre_sifirla(anahtar):
    try:
        kullanici_id, iz = sifirlama_imzasi().loads(anahtar, max_age=SIFIRLAMA_SURESI)
        satirlar = sorgula("SELECT password_hash FROM Users WHERE id = ? AND is_active = 1", (kullanici_id,))
        gecerli = bool(satirlar) and (satirlar[0].password_hash or "")[-16:] == iz
    except (BadSignature, ValueError, TypeError):
        gecerli = False
    if not gecerli:
        flash("Bağlantı geçersiz ya da süresi dolmuş. Yeni bir bağlantı isteyin.", "danger")
        return redirect(url_for("sifremi_unuttum"))
    if request.method == "POST":
        sifre = request.form.get("password", "")
        hata = sifre_hatasi(sifre, request.form.get("password2", ""))
        if hata:
            flash(hata, "danger")
        else:
            calistir("UPDATE Users SET password_hash = ?, session_token = NULL WHERE id = ?",
                     (generate_password_hash(sifre), kullanici_id))
            session.clear()
            flash("Şifreniz değişti. Yeni şifrenizle giriş yapın.", "success")
            return redirect(url_for("giris"))
    return render_template("sifre_sifirla.html")


@app.route('/kayit', methods=["GET", "POST"])
def kayit():
    """Musteri (bireysel ya da kurumsal) kendi hesabini acar. Kullanici adi e-posta adresidir."""
    tur = "kurumsal" if request.values.get("tip") == "kurumsal" else "bireysel"
    if request.method == "POST":
        alan = lambda ad: request.form.get(ad, "").strip()
        ad, soyad, telefon, eposta = alan("first_name"), alan("last_name"), alan("phone"), alan("email").lower()
        sirket, vergi_no = None, None
        sifre = request.form.get("password", "")
        try:
            if not (ad and soyad and telefon and "@" in eposta):
                raise ValueError("Ad, soyad, telefon ve geçerli bir e-posta zorunludur.")
            if len(ad) > 100 or len(soyad) > 100 or len(telefon) > 30 or len(eposta) > 150:
                raise ValueError("Girilen bilgilerden biri çok uzun.")
            if tur == "kurumsal":
                sirket, vergi_no = alan("company_name"), alan("tax_number")
                if not sirket or len(sirket) > 200:
                    raise ValueError("Şirket adı zorunludur.")
                if not (vergi_no.isdigit() and len(vergi_no) in (10, 11)):
                    raise ValueError("Vergi numarası 10 ya da 11 haneli olmalı.")
            hata = sifre_hatasi(sifre, request.form.get("password2", ""))
            if hata:
                raise ValueError(hata)
            # Musteri ve hesabi birlikte olusur. Eski musteri kayitlariyla bilerek eslestirilmez:
            # baskasinin e-postasini yazan biri onun kiralama gecmisini gorebilirdi.
            with islem() as cursor:
                cursor.execute("""
                    SET NOCOUNT ON;
                    INSERT INTO Customers (customer_type, first_name, last_name, company_name, tax_number,
                                           phone, email, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE', SYSDATETIME());
                    SELECT CAST(SCOPE_IDENTITY() AS INT);
                """, ("CORPORATE" if tur == "kurumsal" else "INDIVIDUAL",
                      ad, soyad, sirket, vergi_no, telefon, eposta))
                musteri_id = cursor.fetchone()[0]
                cursor.execute("""
                    INSERT INTO Users (username, email, password_hash, first_name, last_name,
                                       is_active, is_staff, customer_id)
                    VALUES (?, ?, ?, ?, ?, 1, 0, ?)
                """, (eposta, eposta, generate_password_hash(sifre), ad, soyad, musteri_id))
            flash("Hesabınız oluşturuldu. E-posta adresiniz ve şifrenizle giriş yapın.", "success")
            return redirect(url_for("giris", tip=tur))
        except ValueError as hata:
            flash(str(hata), "danger")
        except pyodbc.IntegrityError:
            flash("Bu e-posta adresiyle kayıt yapılamadı. Hesabınız varsa giriş yapın.", "danger")
    return render_template("kayit.html", f=request.form, tur=tur)


@app.route('/cikis', methods=["POST"])
def cikis():
    calistir("UPDATE Users SET session_token = NULL WHERE id = ?", (session["kullanici_id"],))
    session.clear()
    return redirect(url_for("giris"))


# Model fotograflari Wikimedia Commons'tan; yazar ve lisans bilgisi kaynaklar.json'da
with open(os.path.join(app.static_folder, "araclar", "kaynaklar.json"), encoding="utf-8") as dosya:
    FOTOGRAFLAR = json.load(dosya)


@app.template_global()
def arac_foto(marka, model):
    """Modelin fotografi varsa adresini ve kaynagini dondurur, yoksa None."""
    ad = f"{marka}-{model}".lower().replace(" ", "-")
    if ad not in FOTOGRAFLAR:
        return None
    return {**FOTOGRAFLAR[ad], "adres": url_for("static", filename=f"araclar/{ad}.jpg")}


# Musteri sitesindeki manzara ve sehir fotograflari (yine Wikimedia Commons)
with open(os.path.join(app.static_folder, "site", "kaynaklar.json"), encoding="utf-8") as dosya:
    SITE_FOTOGRAFLARI = json.load(dosya)
app.jinja_env.globals["site_fotograflari"] = SITE_FOTOGRAFLARI


@app.template_global()
def site_foto(ad):
    return {**SITE_FOTOGRAFLARI[ad], "adres": url_for("static", filename=f"site/{ad}.jpg")}


@app.template_filter("para")
def para(tutar):
    """1234567.5 -> 1.234.567,50 TL (Turkce yazim)."""
    return f"{tutar:,.2f}".translate(str.maketrans(",.", ".,")) + " ₺"


# Aylik gelir (sozlesmeler) ve maliyet (bakim + masraf); ozet grafigi ve raporlar kullanir
AYLIK_SQL = """
    SELECT ay, SUM(gelir) AS gelir, SUM(maliyet) AS maliyet FROM (
        SELECT FORMAT(start_at, 'yyyy-MM') AS ay, total_amount AS gelir, 0 AS maliyet
        FROM RentalContracts WHERE ? = 0 OR YEAR(start_at) = ?
        UNION ALL
        SELECT FORMAT(maintenance_date, 'yyyy-MM'), 0, total_cost
        FROM MaintenanceRecords WHERE ? = 0 OR YEAR(maintenance_date) = ?
        UNION ALL
        SELECT FORMAT(expense_date, 'yyyy-MM'), 0, amount
        FROM VehicleExpenses WHERE ? = 0 OR YEAR(expense_date) = ?) AS hareket
    GROUP BY ay
    ORDER BY ay DESC
"""


@app.route('/')
def ana_sayfa():
    """Ozet sayfasi: filonun bugunku durumu ve ilgilenilmesi gereken isler."""
    arac_durumu = {r.status: r.adet for r in
                   sorgula("SELECT status, COUNT(*) AS adet FROM Vehicles GROUP BY status")}
    kiradakiler = sorgula("""
        SELECT s.id, s.contract_number, v.plate, s.end_at,
               COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS musteri,
               CASE WHEN s.end_at < SYSDATETIME() THEN 1 ELSE 0 END AS gecikti
        FROM RentalContracts s
        JOIN Vehicles v ON v.id = s.vehicle_id
        JOIN Customers c ON c.id = s.customer_id
        WHERE s.status = 'ACTIVE'
        ORDER BY s.end_at
    """)
    rezervasyon_listesi = sorgula("""
        SELECT TOP 5 r.id, r.reservation_number, r.pickup_at, r.status,
               COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS musteri
        FROM Reservations r
        JOIN Customers c ON c.id = r.customer_id
        WHERE r.status IN ('PENDING', 'CONFIRMED')
        ORDER BY r.pickup_at
    """)
    # Her arac ve bakim turu icin son kayda bakilir
    bakim_listesi = sorgula("""
        SELECT v.plate, t.name AS tur, k.next_maintenance_date, k.next_maintenance_km, v.current_km
        FROM MaintenanceRecords k
        JOIN Vehicles v ON v.id = k.vehicle_id
        JOIN MaintenanceTypes t ON t.id = k.maintenance_type_id
        WHERE (k.next_maintenance_date <= DATEADD(DAY, 30, CAST(SYSDATETIME() AS DATE))
               OR k.next_maintenance_km <= v.current_km + 1000)
          AND NOT EXISTS (SELECT 1 FROM MaintenanceRecords y
                          WHERE y.vehicle_id = k.vehicle_id AND y.maintenance_type_id = k.maintenance_type_id
                            AND y.maintenance_date > k.maintenance_date)
        ORDER BY k.next_maintenance_date
    """)
    ceza_listesi = sorgula("""
        SELECT f.id, v.plate, f.fine_type, f.payment_deadline,
               f.amount - ISNULL((SELECT SUM(p.amount) FROM FinePayments p WHERE p.fine_id = f.id), 0) AS kalan
        FROM TrafficFines f
        JOIN Vehicles v ON v.id = f.vehicle_id
        WHERE f.payment_status <> 'PAID'
        ORDER BY f.payment_deadline
    """)
    # Grafik icin kaydi olan son 6 ay, eskiden yeniye (0 = tum yillar)
    aylik = sorgula(AYLIK_SQL, (0,) * 6)[:6][::-1]
    return render_template("ozet.html", arac_durumu=arac_durumu, kiradakiler=kiradakiler,
                           aylik=aylik, en_buyuk=max([1] + [max(a.gelir, a.maliyet) for a in aylik]),
                           rezervasyonlar=rezervasyon_listesi, bakimlar=bakim_listesi, cezalar=ceza_listesi,
                           ceza_toplam=sum(c.kalan for c in ceza_listesi),
                           belgeler=sorgula(BITEN_BELGE_SQL), belge_turleri={**SIGORTA_TURLERI, **EVRAK_TURLERI},
                           durumlar=REZERVASYON_DURUMLARI, bugun=date.today())


@app.route('/araclar')
def araclar():
    # Arama kutusuna yazilan metin (bos ise tum araclar gelir)
    arama = request.args.get("q", "").strip()
    desen = f"%{arama}%"

    # JOIN ile model ve marka adlari getirilir.
    # ? isaretleri parametreli sorgudur, SQL injection'i onler.
    satirlar = sorgula("""
        SELECT v.id, v.plate, b.name AS marka, m.name AS model,
               v.model_year, v.fuel_type, v.daily_price, v.status
        FROM Vehicles v
        JOIN VehicleModels m ON m.id = v.model_id
        JOIN VehicleBrands b ON b.id = m.brand_id
        WHERE v.plate LIKE ? OR b.name LIKE ? OR m.name LIKE ?
        ORDER BY v.plate
    """, (desen, desen, desen))
    return render_template("araclar.html", araclar=satirlar, arama=arama, fotograflar=FOTOGRAFLAR)


@app.route('/araclar/yeni', methods=["GET", "POST"])
@yetkili_gerekli
def arac_ekle():
    if request.method == "POST":
        try:
            calistir("""
                INSERT INTO Vehicles (plate, model_id, category_id, model_year, fuel_type, transmission,
                                      current_km, daily_price, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, SYSDATETIME(), SYSDATETIME())
            """, form_degerleri())
            flash("Araç eklendi.", "success")
            return redirect(url_for("araclar"))
        except (ValueError, pyodbc.Error):
            flash("Araç eklenemedi. Alanları ve plakanın daha önce kayıtlı olup olmadığını kontrol edin.", "danger")
    # Hata olursa kullanicinin yazdiklari formda kalir
    return form_sayfasi("Yeni araç", request.form)


@app.route('/araclar/<int:arac_id>/duzenle', methods=["GET", "POST"])
@yetkili_gerekli
def arac_duzenle(arac_id):
    arac = arac_bul(arac_id)
    if request.method == "POST":
        try:
            calistir("""
                UPDATE Vehicles
                SET plate = ?, model_id = ?, category_id = ?, model_year = ?, fuel_type = ?, transmission = ?,
                    current_km = ?, daily_price = ?, status = ?, updated_at = SYSDATETIME()
                WHERE id = ?
            """, form_degerleri() + (arac_id,))
            flash("Araç güncellendi.", "success")
            return redirect(url_for("araclar"))
        except (ValueError, pyodbc.Error):
            flash("Araç güncellenemedi. Alanları kontrol edin.", "danger")
            arac = request.form
    return form_sayfasi("Araç düzenle", arac)


# Silme yalnizca POST ile yapilir; bir baglantiya tiklamak veri silmemeli.
@app.route('/araclar/<int:arac_id>/sil', methods=["POST"])
@yetkili_gerekli
def arac_sil(arac_id):
    arac_bul(arac_id)
    try:
        calistir("DELETE FROM Vehicles WHERE id = ?", (arac_id,))
        flash("Araç silindi.", "success")
    except pyodbc.IntegrityError:
        # Yabanci anahtar: bagli sozlesme, bakim, gider veya ceza varsa silinemez
        flash("Bu araca bağlı kayıtlar (sözleşme, bakım, gider, ceza, sigorta, evrak veya rota) olduğu için silinemez.", "danger")
    return redirect(url_for("araclar"))


# ---------- Musteriler ----------
ADRES_TURLERI = {"HOME": "Ev", "WORK": "İş"}


def musteri_bul(musteri_id):
    satirlar = sorgula("SELECT * FROM Customers WHERE id = ?", (musteri_id,))
    if not satirlar:
        abort(404)
    return satirlar[0]


def musteri_degerleri():
    """Bireysel musteride ad-soyad, kurumsalda firma adi zorunludur (veritabaninda da CHECK var)."""
    f = request.form
    alan = lambda ad: f.get(ad, "").strip() or None   # bos metin yerine NULL yazilir
    tur = f.get("customer_type")
    telefon = alan("phone")
    if tur == "INDIVIDUAL":
        ad, soyad, firma, vergi = alan("first_name"), alan("last_name"), None, None
        if not (ad and soyad):
            raise ValueError("Bireysel müşteri için ad ve soyad zorunludur.")
    elif tur == "CORPORATE":
        ad, soyad, firma, vergi = None, None, alan("company_name"), alan("tax_number")
        if not firma:
            raise ValueError("Kurumsal müşteri için firma adı zorunludur.")
    else:
        raise ValueError("Müşteri türü seçilmelidir.")
    if not telefon:
        raise ValueError("Telefon zorunludur.")
    durum = "PASSIVE" if f.get("status") == "PASSIVE" else "ACTIVE"
    return (tur, ad, soyad, firma, vergi, telefon, alan("email"), durum)


@app.route('/musteriler')
def musteriler():
    arama = request.args.get("q", "").strip()
    desen = f"%{arama}%"
    # Alt sorgular: varsayilan adresin sehri ve musterinin sozlesme sayisi
    satirlar = sorgula("""
        SELECT c.id, c.customer_type, c.phone, c.email, c.status,
               COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS ad,
               (SELECT TOP 1 a.city FROM CustomerAddresses a
                WHERE a.customer_id = c.id ORDER BY a.is_default DESC) AS sehir,
               (SELECT COUNT(*) FROM RentalContracts r WHERE r.customer_id = c.id) AS sozlesme
        FROM Customers c
        WHERE ? = '' OR c.first_name + ' ' + c.last_name LIKE ?
              OR c.company_name LIKE ? OR c.phone LIKE ?
        ORDER BY ad
    """, (arama, desen, desen, desen))
    return render_template("musteriler.html", musteriler=satirlar, arama=arama)


@app.route('/musteriler/<int:musteri_id>')
def musteri_detay(musteri_id):
    musteri = musteri_bul(musteri_id)
    adresler = sorgula("SELECT * FROM CustomerAddresses WHERE customer_id = ? ORDER BY is_default DESC, id",
                       (musteri_id,))
    sozlesmeler = sorgula("""
        SELECT r.id, r.contract_number, v.plate, r.start_at, r.end_at, r.total_amount, r.status
        FROM RentalContracts r
        JOIN Vehicles v ON v.id = r.vehicle_id
        WHERE r.customer_id = ?
        ORDER BY r.start_at DESC
    """, (musteri_id,))
    return render_template("musteri_detay.html", musteri=musteri, adresler=adresler,
                           sozlesmeler=sozlesmeler, adres_turleri=ADRES_TURLERI,
                           durumlar=SOZLESME_DURUMLARI)


@app.route('/musteriler/yeni', methods=["GET", "POST"])
@yetkili_gerekli
def musteri_ekle():
    if request.method == "POST":
        try:
            calistir("""
                INSERT INTO Customers (customer_type, first_name, last_name, company_name,
                                       tax_number, phone, email, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, SYSDATETIME())
            """, musteri_degerleri())
            flash("Müşteri eklendi.", "success")
            return redirect(url_for("musteriler"))
        except ValueError as hata:
            flash(str(hata), "danger")
        except pyodbc.Error:
            flash("Müşteri eklenemedi. Bilgilerin daha önce kayıtlı olup olmadığını kontrol edin.", "danger")
    return render_template("musteri_form.html", baslik="Yeni müşteri", musteri=request.form)


@app.route('/musteriler/<int:musteri_id>/duzenle', methods=["GET", "POST"])
@yetkili_gerekli
def musteri_duzenle(musteri_id):
    musteri = musteri_bul(musteri_id)
    if request.method == "POST":
        try:
            calistir("""
                UPDATE Customers
                SET customer_type = ?, first_name = ?, last_name = ?, company_name = ?,
                    tax_number = ?, phone = ?, email = ?, status = ?
                WHERE id = ?
            """, musteri_degerleri() + (musteri_id,))
            flash("Müşteri güncellendi.", "success")
            return redirect(url_for("musteri_detay", musteri_id=musteri_id))
        except ValueError as hata:
            flash(str(hata), "danger")
        except pyodbc.Error:
            flash("Müşteri güncellenemedi. Bilgileri kontrol edin.", "danger")
        musteri = request.form
    return render_template("musteri_form.html", baslik="Müşteri düzenle", musteri=musteri)


@app.route('/musteriler/<int:musteri_id>/sil', methods=["POST"])
@yetkili_gerekli
def musteri_sil(musteri_id):
    musteri_bul(musteri_id)
    # Transaction: adresler ve musteri birlikte silinir; musteri silinemezse adresler de geri gelir.
    conn = baglan()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM CustomerAddresses WHERE customer_id = ?", (musteri_id,))
        cursor.execute("DELETE FROM Users WHERE customer_id = ?", (musteri_id,))   # varsa giris hesabi
        cursor.execute("DELETE FROM Customers WHERE id = ?", (musteri_id,))
        conn.commit()
        flash("Müşteri silindi.", "success")
    except pyodbc.IntegrityError:
        conn.rollback()
        flash("Rezervasyon veya sözleşmesi olan müşteri silinemez. Durumunu Pasif yapabilirsiniz.", "danger")
        return redirect(url_for("musteri_detay", musteri_id=musteri_id))
    finally:
        conn.close()
    return redirect(url_for("musteriler"))


@app.route('/musteriler/<int:musteri_id>/adres', methods=["POST"])
@yetkili_gerekli
def adres_ekle(musteri_id):
    musteri_bul(musteri_id)
    f = request.form
    tur = f.get("address_type")
    sehir = f.get("city", "").strip()
    adres = f.get("address_line", "").strip()
    if tur not in ADRES_TURLERI or not sehir or not adres:
        flash("Adres türü, şehir ve açık adres zorunludur.", "danger")
    else:
        try:
            # Musterinin ilk adresi varsayilan adres olur
            calistir("""
                INSERT INTO CustomerAddresses (customer_id, address_type, country, city,
                                               district, address_line, is_default)
                SELECT ?, ?, N'Türkiye', ?, ?, ?,
                       CASE WHEN EXISTS (SELECT 1 FROM CustomerAddresses WHERE customer_id = ?)
                            THEN 0 ELSE 1 END
            """, (musteri_id, tur, sehir, f.get("district", "").strip() or None, adres, musteri_id))
            flash("Adres eklendi.", "success")
        except pyodbc.Error:
            flash("Adres eklenemedi.", "danger")
    return redirect(url_for("musteri_detay", musteri_id=musteri_id))


# ---------- Rezervasyon ve sozlesme ----------
REZERVASYON_DURUMLARI = {"PENDING": ("Bekliyor", "secondary"), "CONFIRMED": ("Onaylı", "primary"),
                         "COMPLETED": ("Tamamlandı", "success"), "CANCELLED": ("İptal", "dark")}
SOZLESME_DURUMLARI = {"ACTIVE": ("Aktif", "warning"), "COMPLETED": ("Tamamlandı", "success"),
                      "CLOSED": ("Kapandı", "secondary")}
ACIK_REZERVASYON = ("PENDING", "CONFIRMED")

# Verilen kategoride, tarih araligi cakisan sozlesmesi veya acik rezervasyonu olmayan araclar.
# Iki aralik cakisir: baslangic1 < bitis2 VE bitis1 > baslangic2.
# Suresi gecmis ama iade edilmemis arac, geri gelene kadar kiralanamaz.
MUSAIT_ARAC_SQL = """
    SELECT v.id, v.plate, b.name AS marka, m.name AS model, v.model_year,
           v.fuel_type, v.transmission, v.daily_price, v.category_id
    FROM Vehicles v
    JOIN VehicleModels m ON m.id = v.model_id
    JOIN VehicleBrands b ON b.id = m.brand_id
    WHERE (? = 0 OR v.category_id = ?) AND v.category_id IS NOT NULL AND v.status <> 'MAINTENANCE'
      AND NOT EXISTS (
          SELECT 1 FROM RentalContracts s
          WHERE s.vehicle_id = v.id AND s.start_at < ?
            AND CASE WHEN s.status <> 'ACTIVE' THEN COALESCE(s.actual_return_at, s.end_at)
                     WHEN s.end_at > SYSDATETIME() THEN s.end_at
                     ELSE '9999-12-31' END > ?)
      AND NOT EXISTS (
          SELECT 1 FROM Reservations r
          WHERE r.vehicle_id = v.id AND r.status IN ('PENDING', 'CONFIRMED')
            AND r.pickup_at < ? AND r.return_at > ? AND r.id <> ?)
    ORDER BY v.daily_price, v.plate
"""


@contextmanager
def islem():
    """Transaction: icindeki tum sorgular birlikte kaydedilir, hata olursa hepsi geri alinir."""
    conn = baglan()
    try:
        yield conn.cursor()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def musait_araclar(kategori_id, alis, iade, haric_rezervasyon=0):
    return sorgula(MUSAIT_ARAC_SQL, (kategori_id, kategori_id, iade, alis, iade, alis, haric_rezervasyon))


def gun_sayisi(baslangic, bitis):
    """Baslayan her 24 saat bir gun sayilir, en az 1 gun."""
    return max(1, math.ceil((bitis - baslangic).total_seconds() / 86400))


def yeni_numara(cursor, tablo, sutun, on_ek):
    # UPDLOCK, HOLDLOCK: iki kullanici ayni anda ayni numarayi alamaz
    cursor.execute(f"SELECT ISNULL(MAX(CAST(RIGHT({sutun}, 5) AS INT)), 0) + 1 "
                   f"FROM {tablo} WITH (UPDLOCK, HOLDLOCK)")
    return f"{on_ek}-{datetime.now().year}-{cursor.fetchone()[0]:05d}"


def rezervasyon_bul(rezervasyon_id):
    satirlar = sorgula("SELECT * FROM Reservations WHERE id = ?", (rezervasyon_id,))
    if not satirlar:
        abort(404)
    return satirlar[0]


@app.route('/rezervasyonlar')
def rezervasyonlar():
    durum = request.args.get("durum", "")
    satirlar = sorgula("""
        SELECT r.id, r.reservation_number, r.pickup_at, r.return_at, r.estimated_total, r.status,
               COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS musteri,
               k.name AS kategori, v.plate
        FROM Reservations r
        JOIN Customers c ON c.id = r.customer_id
        JOIN VehicleCategories k ON k.id = r.vehicle_category_id
        LEFT JOIN Vehicles v ON v.id = r.vehicle_id
        WHERE ? = '' OR r.status = ?
        ORDER BY r.pickup_at DESC
    """, (durum, durum))
    return render_template("rezervasyonlar.html", rezervasyonlar=satirlar, durum=durum,
                           durumlar=REZERVASYON_DURUMLARI)


@app.route('/rezervasyonlar/yeni', methods=["GET", "POST"])
@yetkili_gerekli
def rezervasyon_ekle():
    # GET: musait arac arama.  POST: rezervasyonu kaydetme.
    f = request.form if request.method == "POST" else request.args
    sonuclar, gun = None, None
    try:
        if f.get("pickup_at") and f.get("return_at") and f.get("category_id"):
            kategori_id, alis, iade = arama_oku(f)
            if alis.date() < datetime.now().date():
                raise ValueError("Alış tarihi geçmişte olamaz.")
            gun = gun_sayisi(alis, iade)
            sonuclar = musait_araclar(kategori_id, alis, iade)

            if request.method == "POST":
                arac = secilen_arac(sonuclar, f)
                yeni_id, numara = rezervasyon_kaydet(int(f["customer_id"]), kategori_id, arac, f, alis, iade)
                flash(f"{numara} numaralı rezervasyon oluşturuldu.", "success")
                return redirect(url_for("rezervasyon_detay", rezervasyon_id=yeni_id))
    except ValueError as hata:
        flash(str(hata), "danger")
    except (KeyError, pyodbc.Error) as hata:
        flash(kayit_hatasi(hata, "Rezervasyon oluşturulamadı. Alanları kontrol edin."), "danger")

    return render_template(
        "rezervasyon_yeni.html", f=f, sonuclar=sonuclar, gun=gun,
        musteriler=sorgula("SELECT id, COALESCE(company_name, first_name + ' ' + last_name) AS ad "
                           "FROM Customers WHERE status = 'ACTIVE' ORDER BY ad"),
        **arama_secenekleri())


def arama_secenekleri():
    return {"kategoriler": sorgula("SELECT id, name FROM VehicleCategories ORDER BY sort_order"),
            "lokasyonlar": sorgula("SELECT id, name, city FROM Locations WHERE is_active = 1 ORDER BY city, name")}


def arama_oku(f):
    """Arac arama formundan kategori ve tarih araligini okur."""
    alis = datetime.strptime(f["pickup_at"], "%Y-%m-%dT%H:%M")
    iade = datetime.strptime(f["return_at"], "%Y-%m-%dT%H:%M")
    if iade <= alis:
        raise ValueError("İade tarihi alış tarihinden sonra olmalı.")
    return int(f["category_id"]), alis, iade


ARAC_DOLU = "Veritabanı bütünlük hatası: bu araç aynı tarihler için başka bir kayıtta. Başka araç seçin."


def kayit_hatasi(hata, genel):
    """Cakisma tetikleyicisinin hatasini (50001) kullaniciya anlasilir gosterir."""
    return ARAC_DOLU if "50001" in str(hata) else genel


def secilen_arac(sonuclar, f):
    arac = next((a for a in sonuclar if str(a.id) == f.get("vehicle_id")), None)
    if not arac:
        raise ValueError(ARAC_DOLU)
    return arac


def rezervasyon_kaydet(musteri_id, kategori_id, arac, f, alis, iade, bekleyen_siniri=None):
    """Bekleyen rezervasyon olusturur; (id, numara) dondurur."""
    with islem() as cursor:
        # yeni_numara tabloyu kilitledigi icin asagidaki kontroller ayni anda gelen istekte de gecerlidir
        numara = yeni_numara(cursor, "Reservations", "reservation_number", "RSV")
        cursor.execute(MUSAIT_ARAC_SQL, (kategori_id, kategori_id, iade, alis, iade, alis, 0))
        if arac.id not in [satir.id for satir in cursor.fetchall()]:
            raise ValueError(ARAC_DOLU)
        if bekleyen_siniri:
            cursor.execute("SELECT COUNT(*) FROM Reservations WHERE customer_id = ? AND status = 'PENDING'",
                           (musteri_id,))
            if cursor.fetchone()[0] >= bekleyen_siniri:
                raise ValueError(f"Onay bekleyen en fazla {bekleyen_siniri} isteğiniz olabilir.")
        cursor.execute("""
            SET NOCOUNT ON;
            INSERT INTO Reservations (reservation_number, customer_id, vehicle_category_id,
                vehicle_id, pickup_location_id, return_location_id, pickup_at, return_at,
                estimated_total, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', SYSDATETIME());
            SELECT CAST(SCOPE_IDENTITY() AS INT);
        """, (numara, musteri_id, arac.category_id, arac.id,
              int(f["pickup_location_id"]), int(f["return_location_id"]),
              alis, iade, gun_sayisi(alis, iade) * arac.daily_price))
        return cursor.fetchone()[0], numara


# ---------- Musteri sayfalari ----------
BEKLEYEN_SINIRI = 3   # onaylanmamis istekler de araci ayirdigi icin sinirlanir


def musteri_oturumu():
    """Musteri sayfalari yalnizca musteri hesabina aciktir."""
    musteri_id = session.get("musteri_id")
    if not musteri_id:
        abort(403)
    return musteri_id


ARAMA_ALANLARI = ("category_id", "pickup_at", "return_at", "pickup_location_id", "return_location_id")


@app.route('/kirala', methods=["GET", "POST"])
def kirala():
    # Arama herkese aciktir; rezervasyon istegi musteri girisi ister
    musteri_id = session.get("musteri_id")
    if "kullanici_id" in session and not musteri_id:
        abort(403)   # personel kendi rezervasyon sayfasini kullanir
    f = request.form if request.method == "POST" else request.args
    if request.method == "POST" and not musteri_id:
        session["donus"] = url_for("kirala", **{ad: f.get(ad, "") for ad in ARAMA_ALANLARI})
        flash("Rezervasyon için giriş yapın ya da hesap oluşturun; aramanız saklandı.", "info")
        return redirect(url_for("giris"))
    sonuclar, gun = None, None
    try:
        if f.get("pickup_at") and f.get("return_at") and f.get("category_id"):
            kategori_id, alis, iade = arama_oku(f)
            if alis <= datetime.now():
                raise ValueError("Alış zamanı ileri bir tarih olmalı.")
            gun = gun_sayisi(alis, iade)
            sonuclar = musait_araclar(kategori_id, alis, iade)

            if request.method == "POST":
                if not sorgula("SELECT 1 FROM Customers WHERE id = ? AND status = 'ACTIVE'", (musteri_id,)):
                    raise ValueError("Hesabınız pasif durumda. Lütfen firmayla iletişime geçin.")
                arac = secilen_arac(sonuclar, f)
                _, numara = rezervasyon_kaydet(musteri_id, kategori_id, arac, f, alis, iade, BEKLEYEN_SINIRI)
                flash(f"{numara} numaralı isteğiniz alındı. Firma onaylayınca durumu burada görünecek.", "success")
                return redirect(url_for("hesabim"))
    except ValueError as hata:
        flash(str(hata), "danger")
    except (KeyError, pyodbc.Error) as hata:
        flash(kayit_hatasi(hata, "İstek gönderilemedi. Alanları kontrol edin."), "danger")
    # Arama yapilmadan once: filodaki modeller ve hazir tarih onerisi (yarin 10:00, 3 gun)
    vitrin = None
    if sonuclar is None:
        vitrin = sorgula("""
            SELECT b.name AS marka, m.name AS model, MIN(v.daily_price) AS fiyat, COUNT(*) AS adet
            FROM Vehicles v
            JOIN VehicleModels m ON m.id = v.model_id
            JOIN VehicleBrands b ON b.id = m.brand_id
            WHERE v.status <> 'MAINTENANCE'
            GROUP BY b.name, m.name
            ORDER BY fiyat, b.name
        """)
    yarin = (datetime.now() + timedelta(days=1)).replace(hour=10, minute=0)
    oneri = {"alis": yarin.strftime("%Y-%m-%dT%H:%M"), "iade": (yarin + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"),
             "en_erken": datetime.now().strftime("%Y-%m-%dT%H:%M")}
    return render_template("kirala.html", f=f, sonuclar=sonuclar, gun=gun, vitrin=vitrin, oneri=oneri,
                           **arama_secenekleri())


@app.route('/hesabim')
def hesabim():
    # Tum sorgular oturumdaki musteri numarasiyla suzulur; adresten numara alinmaz
    musteri_id = musteri_oturumu()
    istekler = sorgula("""
        SELECT r.id, r.reservation_number, r.pickup_at, r.return_at, r.estimated_total, r.status,
               b.name + ' ' + m.name AS arac, v.plate, a.name AS alis_yeri
        FROM Reservations r
        LEFT JOIN Vehicles v ON v.id = r.vehicle_id
        LEFT JOIN VehicleModels m ON m.id = v.model_id
        LEFT JOIN VehicleBrands b ON b.id = m.brand_id
        LEFT JOIN Locations a ON a.id = r.pickup_location_id
        WHERE r.customer_id = ?
        ORDER BY r.pickup_at DESC
    """, (musteri_id,))
    kiralamalar = sorgula("""
        SELECT s.contract_number, v.plate, s.start_at, s.end_at, s.total_amount, s.status
        FROM RentalContracts s
        JOIN Vehicles v ON v.id = s.vehicle_id
        WHERE s.customer_id = ?
        ORDER BY s.start_at DESC
    """, (musteri_id,))
    return render_template("hesabim.html", istekler=istekler, kiralamalar=kiralamalar,
                           durumlar=REZERVASYON_DURUMLARI, sozlesme_durumlari=SOZLESME_DURUMLARI)


@app.route('/hesabim/rezervasyon/<int:rezervasyon_id>/iptal', methods=["POST"])
def hesabim_iptal(rezervasyon_id):
    musteri_id = musteri_oturumu()
    with islem() as cursor:
        # customer_id sarti sayesinde baskasinin kaydi degistirilemez
        cursor.execute("UPDATE Reservations SET status = 'CANCELLED' "
                       "WHERE id = ? AND customer_id = ? AND status = 'PENDING'", (rezervasyon_id, musteri_id))
        degisen = cursor.rowcount
    if degisen:
        flash("İsteğiniz iptal edildi.", "success")
    else:
        flash("Yalnızca onay bekleyen kendi isteğinizi iptal edebilirsiniz.", "danger")
    return redirect(url_for("hesabim"))


@app.route('/rezervasyonlar/<int:rezervasyon_id>')
def rezervasyon_detay(rezervasyon_id):
    satirlar = sorgula("""
        SELECT r.*, COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS musteri,
               k.name AS kategori, a.name AS alis_yeri, i.name AS iade_yeri, v.plate
        FROM Reservations r
        JOIN Customers c ON c.id = r.customer_id
        JOIN VehicleCategories k ON k.id = r.vehicle_category_id
        LEFT JOIN Locations a ON a.id = r.pickup_location_id
        LEFT JOIN Locations i ON i.id = r.return_location_id
        LEFT JOIN Vehicles v ON v.id = r.vehicle_id
        WHERE r.id = ?
    """, (rezervasyon_id,))
    if not satirlar:
        abort(404)
    r = satirlar[0]
    secenekler = []
    if r.status in ACIK_REZERVASYON and not r.vehicle_id:
        secenekler = musait_araclar(r.vehicle_category_id, r.pickup_at, r.return_at, r.id)
    sozlesme = sorgula("SELECT contract_number FROM RentalContracts WHERE reservation_id = ?",
                       (rezervasyon_id,))
    return render_template("rezervasyon_detay.html", r=r, secenekler=secenekler,
                           sozlesme=sozlesme[0] if sozlesme else None,
                           durum=REZERVASYON_DURUMLARI[r.status])


@app.route('/rezervasyonlar/<int:rezervasyon_id>/arac', methods=["POST"])
@yetkili_gerekli
def rezervasyon_arac_ata(rezervasyon_id):
    r = rezervasyon_bul(rezervasyon_id)
    arac = None
    if r.status in ACIK_REZERVASYON:
        arac = next((a for a in musait_araclar(r.vehicle_category_id, r.pickup_at, r.return_at, r.id)
                     if str(a.id) == request.form.get("vehicle_id")), None)
    if arac:
        calistir("UPDATE Reservations SET vehicle_id = ?, estimated_total = ? WHERE id = ?",
                 (arac.id, gun_sayisi(r.pickup_at, r.return_at) * arac.daily_price, r.id))
        flash(f"{arac.plate} plakalı araç atandı.", "success")
    else:
        flash("Araç atanamadı.", "danger")
    return redirect(url_for("rezervasyon_detay", rezervasyon_id=r.id))


@app.route('/rezervasyonlar/<int:rezervasyon_id>/onayla', methods=["POST"])
@yetkili_gerekli
def rezervasyon_onayla(rezervasyon_id):
    r = rezervasyon_bul(rezervasyon_id)
    if r.status == "PENDING" and r.vehicle_id:
        calistir("UPDATE Reservations SET status = 'CONFIRMED' WHERE id = ?", (r.id,))
        flash("Rezervasyon onaylandı.", "success")
    else:
        flash("Yalnızca araç atanmış, bekleyen rezervasyon onaylanabilir.", "danger")
    return redirect(url_for("rezervasyon_detay", rezervasyon_id=r.id))


@app.route('/rezervasyonlar/<int:rezervasyon_id>/iptal', methods=["POST"])
@yetkili_gerekli
def rezervasyon_iptal(rezervasyon_id):
    r = rezervasyon_bul(rezervasyon_id)
    if r.status in ACIK_REZERVASYON:
        calistir("UPDATE Reservations SET status = 'CANCELLED' WHERE id = ?", (r.id,))
        flash("Rezervasyon iptal edildi.", "success")
    else:
        flash("Bu rezervasyon iptal edilemez.", "danger")
    return redirect(url_for("rezervasyon_detay", rezervasyon_id=r.id))


@app.route('/rezervasyonlar/<int:rezervasyon_id>/teslim', methods=["POST"])
@yetkili_gerekli
def rezervasyon_teslim(rezervasyon_id):
    """Onayli rezervasyondan sozlesme olusturur ve araci teslim eder."""
    r = rezervasyon_bul(rezervasyon_id)
    geri = redirect(url_for("rezervasyon_detay", rezervasyon_id=r.id))
    if r.status != "CONFIRMED" or not r.vehicle_id:
        flash("Yalnızca onaylı rezervasyon teslim edilebilir.", "danger")
        return geri
    if r.pickup_at.date() > datetime.now().date() or r.return_at < datetime.now():
        flash("Teslim yalnızca alış gününden itibaren ve iade tarihi geçmeden yapılabilir.", "danger")
        return geri
    arac = arac_bul(r.vehicle_id)
    if arac.status != "AVAILABLE":
        flash("Araç şu an müsait değil, teslim edilemez.", "danger")
        return geri
    try:
        depozito = float(request.form.get("deposit") or 0)
        if not 0 <= depozito < 1_000_000:
            raise ValueError
        with islem() as cursor:
            numara = yeni_numara(cursor, "RentalContracts", "contract_number", "KR")
            cursor.execute("""
                SET NOCOUNT ON;
                INSERT INTO RentalContracts (contract_number, reservation_id, vehicle_id, customer_id,
                    start_at, end_at, pickup_km, daily_rate, deposit_amount, total_amount, status, signed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', SYSDATETIME());
                SELECT CAST(SCOPE_IDENTITY() AS INT);
            """, (numara, r.id, arac.id, r.customer_id, r.pickup_at, r.return_at, arac.current_km,
                  arac.daily_price, depozito, r.estimated_total))
            sozlesme_id = cursor.fetchone()[0]
            cursor.execute("INSERT INTO RentalContractDrivers (contract_id, customer_id, is_primary_driver, "
                           "created_at) VALUES (?, ?, 1, SYSDATETIME())", (sozlesme_id, r.customer_id))
            cursor.execute("UPDATE Reservations SET status = 'COMPLETED' WHERE id = ?", (r.id,))
            cursor.execute("UPDATE Vehicles SET status = 'RENTED', updated_at = SYSDATETIME() WHERE id = ?",
                           (arac.id,))
    except (ValueError, pyodbc.Error):
        flash("Sözleşme oluşturulamadı. Depozito tutarını kontrol edin.", "danger")
        return geri
    flash(f"{numara} sözleşmesi oluşturuldu, araç teslim edildi.", "success")
    return redirect(url_for("sozlesmeler", durum="ACTIVE"))


@app.route('/sozlesmeler')
def sozlesmeler():
    durum = request.args.get("durum", "")
    satirlar = sorgula("""
        SELECT s.id, s.contract_number, v.plate, s.start_at, s.end_at, s.actual_return_at,
               s.pickup_km, s.total_amount, s.status,
               COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS musteri
        FROM RentalContracts s
        JOIN Vehicles v ON v.id = s.vehicle_id
        JOIN Customers c ON c.id = s.customer_id
        WHERE ? = '' OR s.status = ?
        ORDER BY s.start_at DESC
    """, (durum, durum))
    return render_template("sozlesmeler.html", sozlesmeler=satirlar, durum=durum,
                           durumlar=SOZLESME_DURUMLARI)


# ---------- Kira odemeleri ----------
ODEME_TURLERI = {"DEPOSIT": "Depozito", "RENTAL": "Kira", "REFUND": "Depozito iadesi"}
ODEME_YONTEMLERI = {"CASH": "Nakit", "CREDIT_CARD": "Kredi kartı", "BANK_TRANSFER": "Havale/EFT"}


def odeme_kalanlari(sozlesme, odemeler):
    """Her odeme turu icin en fazla ne kadar girilebilecegini hesaplar."""
    toplam = {tur: sum(o.amount for o in odemeler if o.payment_type == tur) for tur in ODEME_TURLERI}
    return {
        "DEPOSIT": sozlesme.deposit_amount - toplam["DEPOSIT"],   # alinacak depozito
        "RENTAL": sozlesme.total_amount - toplam["RENTAL"],       # kalan kira borcu
        "REFUND": toplam["DEPOSIT"] - toplam["REFUND"],           # elde tutulan depozito
    }


@app.route('/sozlesmeler/<int:sozlesme_id>')
def sozlesme_detay(sozlesme_id):
    satirlar = sorgula("""
        SELECT s.*, v.plate, COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS musteri
        FROM RentalContracts s
        JOIN Vehicles v ON v.id = s.vehicle_id
        JOIN Customers c ON c.id = s.customer_id
        WHERE s.id = ?
    """, (sozlesme_id,))
    if not satirlar:
        abort(404)
    s = satirlar[0]
    odemeler = sorgula("SELECT * FROM RentalPayments WHERE contract_id = ? ORDER BY payment_date, id",
                       (sozlesme_id,))
    return render_template("sozlesme_detay.html", s=s, odemeler=odemeler, kalan=odeme_kalanlari(s, odemeler),
                           durum=SOZLESME_DURUMLARI[s.status], turler=ODEME_TURLERI,
                           yontemler=ODEME_YONTEMLERI)


@app.route('/sozlesmeler/<int:sozlesme_id>/odeme', methods=["POST"])
@yetkili_gerekli
def odeme_ekle(sozlesme_id):
    f = request.form
    tur, yontem = f.get("payment_type"), f.get("payment_method")
    try:
        tutar = Decimal(f.get("amount", ""))
        if tur not in ODEME_TURLERI or yontem not in ODEME_YONTEMLERI:
            raise ValueError("Ödeme türü ve yöntemi seçilmelidir.")
        if not tutar.is_finite() or tutar <= 0 or tutar != tutar.quantize(Decimal("0.01")):
            raise ValueError("Tutar sıfırdan büyük ve en fazla iki ondalıklı olmalı.")
        with islem() as cursor:
            # Sozlesme satiri kilitlenir: ayni anda girilen iki odeme siniri asamaz
            cursor.execute("SELECT * FROM RentalContracts WITH (UPDLOCK) WHERE id = ?", (sozlesme_id,))
            s = cursor.fetchone()
            if not s:
                abort(404)
            cursor.execute("SELECT payment_type, amount FROM RentalPayments WHERE contract_id = ?",
                           (sozlesme_id,))
            kalan = odeme_kalanlari(s, cursor.fetchall())
            if tur == "REFUND" and s.status == "ACTIVE":
                raise ValueError("Depozito, araç iade alınmadan geri verilemez.")
            if tutar > kalan[tur]:
                raise ValueError(f"{ODEME_TURLERI[tur]} için en fazla {para(kalan[tur])} girilebilir.")
            cursor.execute("""
                INSERT INTO RentalPayments (contract_id, payment_type, amount, payment_date,
                                            payment_method, transaction_reference)
                VALUES (?, ?, ?, CAST(SYSDATETIME() AS DATE), ?, ?)
            """, (sozlesme_id, tur, tutar, yontem, f.get("transaction_reference", "").strip()[:100] or None))
        flash("Ödeme kaydedildi.", "success")
    except InvalidOperation:
        flash("Geçerli bir tutar girin.", "danger")
    except ValueError as hata:
        flash(str(hata), "danger")
    except pyodbc.Error:
        flash("Ödeme kaydedilemedi.", "danger")
    return redirect(url_for("sozlesme_detay", sozlesme_id=sozlesme_id))


@app.route('/sozlesmeler/<int:sozlesme_id>/iade', methods=["POST"])
@yetkili_gerekli
def sozlesme_iade(sozlesme_id):
    """Araci geri alir; gec iadede gun ucreti eklenir."""
    satirlar = sorgula("SELECT * FROM RentalContracts WHERE id = ?", (sozlesme_id,))
    if not satirlar:
        abort(404)
    s = satirlar[0]
    geri = redirect(url_for("sozlesmeler", durum="ACTIVE"))
    try:
        km = int(request.form["return_km"])
    except (KeyError, ValueError):
        km = -1
    if s.status != "ACTIVE" or km < s.pickup_km:
        flash("İade alınamadı. Sözleşme aktif olmalı ve iade km'si teslim km'sinden küçük olamaz.", "danger")
        return geri
    simdi = datetime.now().replace(microsecond=0)
    gec_tutar = gun_sayisi(s.start_at, simdi) * s.daily_rate if simdi > s.end_at else 0
    toplam = max(s.total_amount, gec_tutar)
    try:
        with islem() as cursor:
            cursor.execute("UPDATE RentalContracts SET status = 'COMPLETED', actual_return_at = ?, "
                           "return_km = ?, total_amount = ? WHERE id = ?", (simdi, km, toplam, s.id))
            cursor.execute("UPDATE Vehicles SET status = 'AVAILABLE', updated_at = SYSDATETIME(), "
                           "current_km = CASE WHEN current_km < ? THEN ? ELSE current_km END WHERE id = ?",
                           (km, km, s.vehicle_id))
    except pyodbc.Error:
        flash("İade kaydedilemedi.", "danger")
        return geri
    flash(f"{s.contract_number} iade alındı. Toplam tutar: {para(toplam)}", "success")
    return geri


# ---------- Bakim, masraf ve trafik cezasi ----------
MASRAF_TURLERI = ["HGS/OGS", "Lastik", "Muayene", "Otopark", "Sigorta", "Temizlik", "Yakıt", "Yıkama"]
CEZA_TURLERI = ["Emniyet kemeri", "Hız ihlali", "Kırmızı ışık", "Park ihlali"]
CEZA_ODEME_DURUMLARI = {"UNPAID": ("Ödenmedi", "danger"), "PARTIAL": ("Kısmi", "warning"),
                        "PAID": ("Ödendi", "success")}
ITIRAZ_DURUMLARI = {"NONE": "Yok", "PENDING": "İnceleniyor", "ACCEPTED": "Kabul", "REJECTED": "Red"}


def para_oku(alan, sifir_olabilir=False):
    """Formdaki tutari Decimal olarak okur; gecersizse ValueError verir."""
    try:
        tutar = Decimal(request.form.get(alan, "").strip())
        gecerli = (tutar.is_finite() and tutar == tutar.quantize(Decimal("0.01"))
                   and (tutar >= 0 if sifir_olabilir else tutar > 0) and tutar < 10_000_000)
    except InvalidOperation:
        gecerli = False
    if not gecerli:
        raise ValueError("Tutar alanlarını kontrol edin.")
    return tutar


def tarih_oku(alan):
    """Formdaki tarihi okur; bos veya gelecekte olamaz."""
    try:
        gun = datetime.strptime(request.form.get(alan, ""), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Tarih girin.")
    if gun > date.today():
        raise ValueError("Tarih gelecekte olamaz.")
    return gun


def arac_secenekleri():
    return sorgula("SELECT id, plate, current_km FROM Vehicles ORDER BY plate")


@app.route('/bakimlar')
def bakimlar():
    arama = request.args.get("q", "").strip()
    yaklasan = request.args.get("yaklasan") == "1"
    # Yaklasan: aracin o turdeki SON bakimina gore tarihi 30 gun, km'si 1000 icinde kalanlar (gecmisler dahil)
    satirlar = sorgula("""
        SELECT k.*, v.plate, v.current_km, t.name AS tur
        FROM MaintenanceRecords k
        JOIN Vehicles v ON v.id = k.vehicle_id
        JOIN MaintenanceTypes t ON t.id = k.maintenance_type_id
        WHERE v.plate LIKE ?
          AND (? = 0 OR (
                (k.next_maintenance_date <= DATEADD(DAY, 30, CAST(SYSDATETIME() AS DATE))
                 OR k.next_maintenance_km <= v.current_km + 1000)
                AND NOT EXISTS (SELECT 1 FROM MaintenanceRecords y
                                WHERE y.vehicle_id = k.vehicle_id
                                  AND y.maintenance_type_id = k.maintenance_type_id
                                  AND y.maintenance_date > k.maintenance_date)))
        ORDER BY k.maintenance_date DESC, k.id DESC
    """, (f"%{arama}%", int(yaklasan)))
    return render_template("bakimlar.html", bakimlar=satirlar, arama=arama, yaklasan=yaklasan,
                           toplam=sum(k.total_cost for k in satirlar))


@app.route('/bakimlar/yeni', methods=["GET", "POST"])
@yetkili_gerekli
def bakim_ekle():
    if request.method == "POST":
        f = request.form
        try:
            gun = tarih_oku("maintenance_date")
            km = int(f["km_at_service"])
            if km < 0:
                raise ValueError("Km negatif olamaz.")
            degerler = (gun, km, f.get("description", "").strip()[:1000] or None,
                        para_oku("labor_cost", True), para_oku("parts_cost", True),
                        f.get("invoice_number", "").strip()[:50] or None)
            # Sonraki bakim tarihi ve km'si, bakim turunun araligindan hesaplanir
            calistir("""
                INSERT INTO MaintenanceRecords (vehicle_id, maintenance_type_id, maintenance_date,
                    km_at_service, description, labor_cost, parts_cost, invoice_number,
                    next_maintenance_date, next_maintenance_km)
                SELECT ?, t.id, ?, ?, ?, ?, ?, ?,
                       DATEADD(MONTH, t.default_interval_months, CAST(? AS DATE)),
                       ? + t.default_interval_km
                FROM MaintenanceTypes t WHERE t.id = ?
            """, (int(f["vehicle_id"]),) + degerler + (gun, km, int(f["maintenance_type_id"])))
            flash("Bakım kaydı eklendi.", "success")
            return redirect(url_for("bakimlar"))
        except ValueError as hata:
            flash(str(hata), "danger")
        except (KeyError, pyodbc.Error):
            flash("Bakım kaydedilemedi. Alanları kontrol edin.", "danger")
    return render_template("bakim_form.html", f=request.form, araclar=arac_secenekleri(),
                           turler=sorgula("SELECT id, name FROM MaintenanceTypes WHERE is_active = 1 ORDER BY name"),
                           bugun=date.today().isoformat())


@app.route('/masraflar')
def masraflar():
    arama = request.args.get("q", "").strip()
    tur = request.args.get("tur", "")
    satirlar = sorgula("""
        SELECT m.*, v.plate
        FROM VehicleExpenses m
        JOIN Vehicles v ON v.id = m.vehicle_id
        WHERE v.plate LIKE ? AND (? = '' OR m.expense_type = ?)
        ORDER BY m.expense_date DESC, m.id DESC
    """, (f"%{arama}%", tur, tur))
    return render_template("masraflar.html", masraflar=satirlar, arama=arama, tur=tur, turler=MASRAF_TURLERI,
                           toplam=sum(m.amount for m in satirlar))


@app.route('/masraflar/yeni', methods=["GET", "POST"])
@yetkili_gerekli
def masraf_ekle():
    if request.method == "POST":
        f = request.form
        try:
            if f.get("expense_type") not in MASRAF_TURLERI:
                raise ValueError("Masraf türü seçin.")
            calistir("""
                INSERT INTO VehicleExpenses (vehicle_id, expense_type, expense_date, amount,
                                             invoice_number, description)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (int(f["vehicle_id"]), f["expense_type"], tarih_oku("expense_date"), para_oku("amount"),
                  f.get("invoice_number", "").strip()[:50] or None,
                  f.get("description", "").strip()[:1000] or None))
            flash("Masraf eklendi.", "success")
            return redirect(url_for("masraflar"))
        except ValueError as hata:
            flash(str(hata), "danger")
        except (KeyError, pyodbc.Error):
            flash("Masraf kaydedilemedi. Alanları kontrol edin.", "danger")
    return render_template("masraf_form.html", f=request.form, araclar=arac_secenekleri(),
                           turler=MASRAF_TURLERI, bugun=date.today().isoformat())


@app.route('/cezalar')
def cezalar():
    arama = request.args.get("q", "").strip()
    durum = request.args.get("durum", "")
    satirlar = sorgula("""
        SELECT f.*, v.plate, s.contract_number,
               COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS surucu,
               f.amount - ISNULL((SELECT SUM(p.amount) FROM FinePayments p WHERE p.fine_id = f.id), 0) AS kalan
        FROM TrafficFines f
        JOIN Vehicles v ON v.id = f.vehicle_id
        LEFT JOIN RentalContracts s ON s.id = f.contract_id
        LEFT JOIN RentalContractDrivers d ON d.id = f.driver_id
        LEFT JOIN Customers c ON c.id = d.customer_id
        WHERE v.plate LIKE ? AND (? = '' OR f.payment_status = ?)
        ORDER BY f.fine_date DESC, f.id DESC
    """, (f"%{arama}%", durum, durum))
    return render_template("cezalar.html", cezalar=satirlar, arama=arama, durum=durum,
                           durumlar=CEZA_ODEME_DURUMLARI, toplam=sum(c.kalan for c in satirlar))


@app.route('/cezalar/yeni', methods=["GET", "POST"])
@yetkili_gerekli
def ceza_ekle():
    if request.method == "POST":
        f = request.form
        try:
            if f.get("fine_type") not in CEZA_TURLERI:
                raise ValueError("Ceza türü seçin.")
            gun = tarih_oku("fine_date")
            arac_id = int(f["vehicle_id"])
            tutar = para_oku("amount")
            with islem() as cursor:
                # Ceza tarihinde araci kiralamis olan sozlesme ve asil surucu otomatik bulunur
                cursor.execute("""
                    SELECT TOP 1 s.id AS sozlesme_id, d.id AS surucu_id, s.contract_number
                    FROM RentalContracts s
                    LEFT JOIN RentalContractDrivers d ON d.contract_id = s.id
                    WHERE s.vehicle_id = ? AND CAST(s.start_at AS DATE) <= ?
                      AND (CAST(s.actual_return_at AS DATE) >= ? OR (s.actual_return_at IS NULL AND s.status = 'ACTIVE'))
                    ORDER BY s.start_at DESC, d.is_primary_driver DESC, d.id
                """, (arac_id, gun, gun))
                eslesen = cursor.fetchone()
                cursor.execute("""
                    SET NOCOUNT ON;
                    INSERT INTO TrafficFines (vehicle_id, driver_id, contract_id, fine_number, fine_date,
                        notification_date, fine_type, amount, payment_deadline, payment_status, objection_status)
                    VALUES (?, ?, ?, ?, ?, CAST(SYSDATETIME() AS DATE), ?, ?,
                            DATEADD(DAY, 15, CAST(SYSDATETIME() AS DATE)), 'UNPAID', 'NONE');
                    SELECT CAST(SCOPE_IDENTITY() AS INT);
                """, (arac_id, eslesen.surucu_id if eslesen else None, eslesen.sozlesme_id if eslesen else None,
                      f.get("fine_number", "").strip()[:40] or None, gun, f["fine_type"], tutar))
                ceza_id = cursor.fetchone()[0]
            flash(f"Ceza kaydedildi, {eslesen.contract_number} sözleşmesiyle eşleşti." if eslesen
                  else "Ceza kaydedildi. O tarihte araç kirada değildi.", "success")
            return redirect(url_for("ceza_detay", ceza_id=ceza_id))
        except ValueError as hata:
            flash(str(hata), "danger")
        except (KeyError, pyodbc.Error):
            flash("Ceza kaydedilemedi. Alanları kontrol edin.", "danger")
    return render_template("ceza_form.html", f=request.form, araclar=arac_secenekleri(),
                           turler=CEZA_TURLERI, bugun=date.today().isoformat())


@app.route('/cezalar/<int:ceza_id>')
def ceza_detay(ceza_id):
    satirlar = sorgula("""
        SELECT f.*, v.plate, s.contract_number,
               COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS surucu
        FROM TrafficFines f
        JOIN Vehicles v ON v.id = f.vehicle_id
        LEFT JOIN RentalContracts s ON s.id = f.contract_id
        LEFT JOIN RentalContractDrivers d ON d.id = f.driver_id
        LEFT JOIN Customers c ON c.id = d.customer_id
        WHERE f.id = ?
    """, (ceza_id,))
    if not satirlar:
        abort(404)
    ceza = satirlar[0]
    odemeler = sorgula("SELECT * FROM FinePayments WHERE fine_id = ? ORDER BY payment_date, id", (ceza_id,))
    return render_template("ceza_detay.html", c=ceza, odemeler=odemeler,
                           kalan=ceza.amount - sum(o.amount for o in odemeler),
                           durum=CEZA_ODEME_DURUMLARI[ceza.payment_status],
                           itirazlar=ITIRAZ_DURUMLARI, yontemler=ODEME_YONTEMLERI)


@app.route('/cezalar/<int:ceza_id>/odeme', methods=["POST"])
@yetkili_gerekli
def ceza_odeme_ekle(ceza_id):
    try:
        yontem = request.form.get("payment_method")
        if yontem not in ODEME_YONTEMLERI:
            raise ValueError("Ödeme yöntemi seçin.")
        tutar = para_oku("amount")
        # Odeme kaydi ve cezanin durumu birlikte degisir; ceza satiri kilitlenir
        with islem() as cursor:
            cursor.execute("SELECT amount FROM TrafficFines WITH (UPDLOCK) WHERE id = ?", (ceza_id,))
            ceza = cursor.fetchone()
            if not ceza:
                abort(404)
            cursor.execute("SELECT ISNULL(SUM(amount), 0) FROM FinePayments WHERE fine_id = ?", (ceza_id,))
            kalan = ceza.amount - cursor.fetchone()[0]
            if tutar > kalan:
                raise ValueError(f"En fazla {para(kalan)} ödenebilir.")
            cursor.execute("INSERT INTO FinePayments (fine_id, amount, payment_date, payment_method, "
                           "transaction_reference) VALUES (?, ?, CAST(SYSDATETIME() AS DATE), ?, ?)",
                           (ceza_id, tutar, yontem,
                            request.form.get("transaction_reference", "").strip()[:100] or None))
            cursor.execute("UPDATE TrafficFines SET payment_status = ? WHERE id = ?",
                           ("PAID" if tutar == kalan else "PARTIAL", ceza_id))
        flash("Ödeme kaydedildi.", "success")
    except ValueError as hata:
        flash(str(hata), "danger")
    except pyodbc.Error:
        flash("Ödeme kaydedilemedi.", "danger")
    return redirect(url_for("ceza_detay", ceza_id=ceza_id))


@app.route('/cezalar/<int:ceza_id>/itiraz', methods=["POST"])
@yetkili_gerekli
def ceza_itiraz(ceza_id):
    durum = request.form.get("objection_status")
    if durum in ITIRAZ_DURUMLARI:
        calistir("UPDATE TrafficFines SET objection_status = ? WHERE id = ?", (durum, ceza_id))
        flash("İtiraz durumu güncellendi.", "success")
    return redirect(url_for("ceza_detay", ceza_id=ceza_id))


# ---------- Raporlar ----------
@app.route('/raporlar')
def raporlar():
    yil = request.args.get("yil", type=int)   # 0 = tum yillar
    if yil is None:
        # Varsayilan: son kiralamanin yili (gelir kaydi olmayan yillar toplami yaniltmasin)
        yil = sorgula("SELECT ISNULL(YEAR(MAX(start_at)), 0) FROM RentalContracts")[0][0]

    # Arac basina gelir ve maliyet. Her tablo ONCE arac bazinda toplanir, sonra baglanir;
    # dogrudan JOIN edilseydi satirlar carpilir ve tutarlar sisirdi.
    arac_raporu = sorgula("""
        WITH gelir AS (
            SELECT vehicle_id, SUM(total_amount) AS tutar, COUNT(*) AS adet FROM RentalContracts
            WHERE ? = 0 OR YEAR(start_at) = ? GROUP BY vehicle_id),
        bakim AS (
            SELECT vehicle_id, SUM(total_cost) AS tutar FROM MaintenanceRecords
            WHERE ? = 0 OR YEAR(maintenance_date) = ? GROUP BY vehicle_id),
        masraf AS (
            SELECT vehicle_id, SUM(amount) AS tutar FROM VehicleExpenses
            WHERE ? = 0 OR YEAR(expense_date) = ? GROUP BY vehicle_id)
        SELECT v.plate, b.name + ' ' + m.name AS model, ISNULL(g.adet, 0) AS kiralama,
               ISNULL(g.tutar, 0) AS gelir, ISNULL(k.tutar, 0) AS bakim, ISNULL(x.tutar, 0) AS masraf,
               ISNULL(g.tutar, 0) - ISNULL(k.tutar, 0) - ISNULL(x.tutar, 0) AS net
        FROM Vehicles v
        JOIN VehicleModels m ON m.id = v.model_id
        JOIN VehicleBrands b ON b.id = m.brand_id
        LEFT JOIN gelir g ON g.vehicle_id = v.id
        LEFT JOIN bakim k ON k.vehicle_id = v.id
        LEFT JOIN masraf x ON x.vehicle_id = v.id
        ORDER BY net DESC, v.plate
    """, (yil,) * 6)

    aylik = sorgula(AYLIK_SQL, (yil,) * 6)

    kategoriler = sorgula("""
        SELECT k.name, COUNT(s.id) AS kiralama, ISNULL(SUM(s.total_amount), 0) AS gelir
        FROM VehicleCategories k
        LEFT JOIN Vehicles v ON v.category_id = k.id
        LEFT JOIN RentalContracts s ON s.vehicle_id = v.id AND (? = 0 OR YEAR(s.start_at) = ?)
        GROUP BY k.id, k.name
        ORDER BY gelir DESC
    """, (yil, yil))

    musteriler_raporu = sorgula("""
        SELECT TOP 5 c.id, COALESCE(c.company_name, c.first_name + ' ' + c.last_name) AS ad,
               COUNT(*) AS kiralama, SUM(s.total_amount) AS gelir
        FROM Customers c
        JOIN RentalContracts s ON s.customer_id = c.id
        WHERE ? = 0 OR YEAR(s.start_at) = ?
        GROUP BY c.id, c.company_name, c.first_name, c.last_name
        ORDER BY gelir DESC
    """, (yil, yil))

    yillar = [r.yil for r in sorgula("""
        SELECT YEAR(start_at) AS yil FROM RentalContracts
        UNION SELECT YEAR(maintenance_date) FROM MaintenanceRecords
        UNION SELECT YEAR(expense_date) FROM VehicleExpenses
        ORDER BY yil DESC
    """)]
    durumlar = {r.status: r.adet for r in sorgula("SELECT status, COUNT(*) AS adet FROM Vehicles GROUP BY status")}
    ceza_borcu = sorgula("""
        SELECT ISNULL(SUM(f.amount), 0) - ISNULL((SELECT SUM(amount) FROM FinePayments), 0) FROM TrafficFines f
    """)[0][0]

    gelir = sum(a.gelir for a in arac_raporu)
    maliyet = sum(a.bakim + a.masraf for a in arac_raporu)
    return render_template(
        "raporlar.html", yil=yil, yillar=yillar, gelir=gelir, maliyet=maliyet, ceza_borcu=ceza_borcu,
        durumlar=durumlar, aylik=aylik, kategoriler=kategoriler, musteriler=musteriler_raporu,
        en_iyi=arac_raporu[:10], en_kotu=arac_raporu[::-1][:10],
        # Cubuk genisligi en buyuk aylik tutara oranlanir (0'a bolme olmasin diye en az 1)
        en_buyuk=max([1] + [max(a.gelir, a.maliyet) for a in aylik]))


# ---------- Sigorta, evrak ve rota ----------
SIGORTA_TURLERI = {"TRAFIK": "Trafik sigortası", "KASKO": "Kasko"}
EVRAK_TURLERI = {"RUHSAT": "Ruhsat", "MUAYENE": "Muayene", "EMISYON": "Egzoz emisyon", "DIGER": "Diğer"}

# Her arac ve tur icin en gec biten kayda bakilir; yenilenmis eski police uyari vermez
BITEN_BELGE_SQL = """
    SELECT v.plate, x.tur, x.bitis FROM (
        SELECT vehicle_id, insurance_type AS tur, MAX(end_date) AS bitis
        FROM VehicleInsurances GROUP BY vehicle_id, insurance_type
        UNION ALL
        SELECT vehicle_id, document_type, MAX(expiry_date)
        FROM VehicleDocuments WHERE expiry_date IS NOT NULL GROUP BY vehicle_id, document_type) x
    JOIN Vehicles v ON v.id = x.vehicle_id
    WHERE x.bitis <= DATEADD(DAY, 30, CAST(SYSDATETIME() AS DATE))
    ORDER BY x.bitis
"""


def gun_oku(alan, zorunlu=True):
    """Gelecek tarih olabilen alanlar icin (police bitisi gibi)."""
    metin = request.form.get(alan, "")
    if not metin and not zorunlu:
        return None
    try:
        return datetime.strptime(metin, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Tarih alanlarını kontrol edin.")


def metin_oku(alan, uzunluk, zorunlu=False):
    deger = request.form.get(alan, "").strip()[:uzunluk]
    if zorunlu and not deger:
        raise ValueError("Zorunlu alanları doldurun.")
    return deger or None


def kayit_formu(ekle, sayfa):
    """POST ise yetkiyi denetleyip kaydi ekler. Basariliysa yonlendirme, degilse None dondurur."""
    if request.method != "POST":
        return None
    if not session.get("yetkili"):
        abort(403)
    try:
        ekle()
        flash("Kayıt eklendi.", "success")
        return redirect(url_for(sayfa))
    except ValueError as hata:
        flash(str(hata), "danger")
    except (KeyError, pyodbc.Error):
        flash("Kayıt eklenemedi. Alanları ve kaydın daha önce girilip girilmediğini kontrol edin.", "danger")
    return None


@app.route('/sigortalar', methods=["GET", "POST"])
def sigortalar():
    def ekle():
        tur = request.form.get("insurance_type")
        if tur not in SIGORTA_TURLERI:
            raise ValueError("Sigorta türü seçin.")
        arac_id = int(request.form["vehicle_id"])
        bas, bit = gun_oku("start_date"), gun_oku("end_date")
        if bit <= bas:
            raise ValueError("Bitiş tarihi başlangıçtan sonra olmalı.")
        degerler = (arac_id, tur, metin_oku("company", 100, True), metin_oku("policy_number", 50, True),
                    bas, bit, para_oku("premium"))
        with islem() as cursor:
            # Ayni aracta ayni turden donemi cakisan ikinci police olamaz
            cursor.execute("SELECT COUNT(*) FROM VehicleInsurances WITH (UPDLOCK, HOLDLOCK) "
                           "WHERE vehicle_id = ? AND insurance_type = ? AND start_date < ? AND end_date > ?",
                           (arac_id, tur, bit, bas))
            if cursor.fetchone()[0]:
                raise ValueError("Bu aracın bu dönemde aynı türden poliçesi var.")
            cursor.execute("INSERT INTO VehicleInsurances (vehicle_id, insurance_type, company, policy_number, "
                           "start_date, end_date, premium) VALUES (?, ?, ?, ?, ?, ?, ?)", degerler)

    yonlendirme = kayit_formu(ekle, "sigortalar")
    if yonlendirme:
        return yonlendirme
    arama = request.args.get("q", "").strip()
    satirlar = sorgula("""
        SELECT s.*, v.plate FROM VehicleInsurances s
        JOIN Vehicles v ON v.id = s.vehicle_id
        WHERE v.plate LIKE ? ORDER BY s.end_date, v.plate
    """, (f"%{arama}%",))
    return render_template("sigortalar.html", kayitlar=satirlar, arama=arama, f=request.form,
                           araclar=arac_secenekleri(), turler=SIGORTA_TURLERI, bugun=date.today())


@app.route('/evraklar', methods=["GET", "POST"])
def evraklar():
    def ekle():
        tur = request.form.get("document_type")
        if tur not in EVRAK_TURLERI:
            raise ValueError("Evrak türü seçin.")
        verilis, bitis = gun_oku("issue_date"), gun_oku("expiry_date", zorunlu=False)
        if bitis and bitis <= verilis:
            raise ValueError("Geçerlilik tarihi veriliş tarihinden sonra olmalı.")
        calistir("INSERT INTO VehicleDocuments (vehicle_id, document_type, document_number, issue_date, "
                 "expiry_date, notes) VALUES (?, ?, ?, ?, ?, ?)",
                 (int(request.form["vehicle_id"]), tur, metin_oku("document_number", 50), verilis, bitis,
                  metin_oku("notes", 500)))

    yonlendirme = kayit_formu(ekle, "evraklar")
    if yonlendirme:
        return yonlendirme
    arama = request.args.get("q", "").strip()
    satirlar = sorgula("""
        SELECT e.*, v.plate FROM VehicleDocuments e
        JOIN Vehicles v ON v.id = e.vehicle_id
        WHERE v.plate LIKE ? ORDER BY v.plate, e.document_type, e.issue_date DESC
    """, (f"%{arama}%",))
    return render_template("evraklar.html", kayitlar=satirlar, arama=arama, f=request.form,
                           araclar=arac_secenekleri(), turler=EVRAK_TURLERI, bugun=date.today())


@app.route('/rotalar', methods=["GET", "POST"])
def rotalar():
    def ekle():
        arac_id = int(request.form["vehicle_id"])
        bas_km, son_km = int(request.form["start_km"]), int(request.form["end_km"])
        if not 0 <= bas_km <= son_km < 10_000_000:
            raise ValueError("Bitiş km'si başlangıç km'sinden küçük olamaz.")
        degerler = (arac_id, tarih_oku("trip_date"), metin_oku("origin", 100, True),
                    metin_oku("destination", 100, True), bas_km, son_km, metin_oku("purpose", 200))
        # Yolculuk kaydi ve aracin guncel km'si birlikte degisir
        with islem() as cursor:
            cursor.execute("INSERT INTO VehicleTrips (vehicle_id, trip_date, origin, destination, start_km, "
                           "end_km, purpose) VALUES (?, ?, ?, ?, ?, ?, ?)", degerler)
            cursor.execute("UPDATE Vehicles SET current_km = ?, updated_at = SYSDATETIME() "
                           "WHERE id = ? AND current_km < ?", (son_km, arac_id, son_km))

    yonlendirme = kayit_formu(ekle, "rotalar")
    if yonlendirme:
        return yonlendirme
    arama = request.args.get("q", "").strip()
    satirlar = sorgula("""
        SELECT t.*, v.plate FROM VehicleTrips t
        JOIN Vehicles v ON v.id = t.vehicle_id
        WHERE v.plate LIKE ? ORDER BY t.trip_date DESC, t.id DESC
    """, (f"%{arama}%",))
    return render_template("rotalar.html", kayitlar=satirlar, arama=arama, f=request.form,
                           araclar=arac_secenekleri(), toplam_km=sum(t.distance_km for t in satirlar),
                           bugun=date.today())


# Yanlis girilen kaydi silmek icin; tablo adi kullanicidan degil bu sozlukten gelir
SILINEBILIR = {"sigortalar": "VehicleInsurances", "evraklar": "VehicleDocuments", "rotalar": "VehicleTrips"}


@app.route('/<any(sigortalar, evraklar, rotalar):sayfa>/<int:kayit_id>/sil', methods=["POST"])
@yetkili_gerekli
def kayit_sil(sayfa, kayit_id):
    calistir(f"DELETE FROM {SILINEBILIR[sayfa]} WHERE id = ?", (kayit_id,))
    flash("Kayıt silindi.", "success")
    return redirect(url_for(sayfa))


if __name__ == '__main__':
    app.run(debug=True, port=PORT)
