from flask import Flask, render_template, request, redirect, url_for, flash, abort
import pyodbc

app = Flask(__name__)
# flash() mesajlari icin gerekli
app.secret_key = "gelistirme-anahtari"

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
def arac_sil(arac_id):
    arac_bul(arac_id)
    try:
        calistir("DELETE FROM Vehicles WHERE id = ?", (arac_id,))
        flash("Araç silindi.")
    except pyodbc.IntegrityError:
        # Yabanci anahtar: bagli sozlesme, bakim, gider veya ceza varsa silinemez
        flash("Bu araca bağlı kayıtlar (sözleşme, bakım, gider veya ceza) olduğu için silinemez.")
    return redirect(url_for("araclar"))


if __name__ == '__main__':
    app.run(debug=True)
