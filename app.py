import os
import secrets
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, flash, abort, session
from werkzeug.security import check_password_hash
import pyodbc

app = Flask(__name__)
# Oturum cerezini imzalar. Repoya sabit anahtar yazilmaz; ortam degiskeni yoksa rastgele uretilir.
app.secret_key = os.environ.get("FILO_SECRET_KEY") or secrets.token_hex(32)
# Baska sitelerden gonderilen formlarda oturum cerezi gitmez
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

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
    return render_template("arac_form.html", baslik=baslik, arac=arac, modeller=modeller,
                           yakitlar=YAKITLAR, vitesler=VITESLER, durumlar=DURUMLAR)


# Her istekten once calisir: giris yapmayan kullanici yalnizca giris sayfasini gorur.
@app.before_request
def giris_kontrolu():
    if request.endpoint not in ("giris", "static") and "kullanici_id" not in session:
        return redirect(url_for("giris"))


def yetkili_gerekli(fonksiyon):
    """Ekleme, duzenleme, silme yalnizca is_staff kullanicilara aciktir."""
    @wraps(fonksiyon)
    def kontrol(*args, **kwargs):
        if not session.get("yetkili"):
            abort(403)
        return fonksiyon(*args, **kwargs)
    return kontrol


@app.route('/giris', methods=["GET", "POST"])
def giris():
    if request.method == "POST":
        satirlar = sorgula(
            "SELECT id, username, password_hash, is_staff FROM Users WHERE username = ? AND is_active = 1",
            (request.form.get("username", "").strip(),))
        kullanici = satirlar[0] if satirlar else None
        # Sifre duz saklanmaz; girilen sifre, kayitli hash ile karsilastirilir.
        if kullanici and kullanici.password_hash and check_password_hash(
                kullanici.password_hash, request.form.get("password", "")):
            session.clear()
            session["kullanici_id"] = kullanici.id
            session["kullanici_adi"] = kullanici.username
            session["yetkili"] = bool(kullanici.is_staff)
            return redirect(url_for("araclar"))
        flash("Kullanıcı adı veya şifre hatalı.")
    return render_template("giris.html")


@app.route('/cikis', methods=["POST"])
def cikis():
    session.clear()
    return redirect(url_for("giris"))


@app.route('/')
def ana_sayfa():
    return redirect(url_for("araclar"))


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
    return render_template("araclar.html", araclar=satirlar, arama=arama)


@app.route('/araclar/yeni', methods=["GET", "POST"])
@yetkili_gerekli
def arac_ekle():
    if request.method == "POST":
        try:
            calistir("""
                INSERT INTO Vehicles (plate, model_id, model_year, fuel_type, transmission,
                                      current_km, daily_price, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, SYSDATETIME(), SYSDATETIME())
            """, form_degerleri())
            flash("Araç eklendi.")
            return redirect(url_for("araclar"))
        except (ValueError, pyodbc.Error):
            flash("Araç eklenemedi. Alanları ve plakanın daha önce kayıtlı olup olmadığını kontrol edin.")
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
                SET plate = ?, model_id = ?, model_year = ?, fuel_type = ?, transmission = ?,
                    current_km = ?, daily_price = ?, status = ?, updated_at = SYSDATETIME()
                WHERE id = ?
            """, form_degerleri() + (arac_id,))
            flash("Araç güncellendi.")
            return redirect(url_for("araclar"))
        except (ValueError, pyodbc.Error):
            flash("Araç güncellenemedi. Alanları kontrol edin.")
            arac = request.form
    return form_sayfasi("Araç düzenle", arac)


# Silme yalnizca POST ile yapilir; bir baglantiya tiklamak veri silmemeli.
@app.route('/araclar/<int:arac_id>/sil', methods=["POST"])
@yetkili_gerekli
def arac_sil(arac_id):
    arac_bul(arac_id)
    try:
        calistir("DELETE FROM Vehicles WHERE id = ?", (arac_id,))
        flash("Araç silindi.")
    except pyodbc.IntegrityError:
        # Yabanci anahtar: bagli sozlesme, bakim, gider veya ceza varsa silinemez
        flash("Bu araca bağlı kayıtlar (sözleşme, bakım, gider veya ceza) olduğu için silinemez.")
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
        SELECT r.contract_number, v.plate, r.start_at, r.end_at, r.total_amount, r.status
        FROM RentalContracts r
        JOIN Vehicles v ON v.id = r.vehicle_id
        WHERE r.customer_id = ?
        ORDER BY r.start_at DESC
    """, (musteri_id,))
    return render_template("musteri_detay.html", musteri=musteri, adresler=adresler,
                           sozlesmeler=sozlesmeler, adres_turleri=ADRES_TURLERI)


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
            flash("Müşteri eklendi.")
            return redirect(url_for("musteriler"))
        except ValueError as hata:
            flash(str(hata))
        except pyodbc.Error:
            flash("Müşteri eklenemedi. Bilgilerin daha önce kayıtlı olup olmadığını kontrol edin.")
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
            flash("Müşteri güncellendi.")
            return redirect(url_for("musteri_detay", musteri_id=musteri_id))
        except ValueError as hata:
            flash(str(hata))
        except pyodbc.Error:
            flash("Müşteri güncellenemedi. Bilgileri kontrol edin.")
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
        cursor.execute("DELETE FROM Customers WHERE id = ?", (musteri_id,))
        conn.commit()
        flash("Müşteri silindi.")
    except pyodbc.IntegrityError:
        conn.rollback()
        flash("Rezervasyon veya sözleşmesi olan müşteri silinemez. Durumunu Pasif yapabilirsiniz.")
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
        flash("Adres türü, şehir ve açık adres zorunludur.")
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
            flash("Adres eklendi.")
        except pyodbc.Error:
            flash("Adres eklenemedi.")
    return redirect(url_for("musteri_detay", musteri_id=musteri_id))


if __name__ == '__main__':
    app.run(debug=True)
