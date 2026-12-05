from flask import Flask, render_template, request
import pyodbc

app = Flask(__name__)

def baglan():
    return pyodbc.connect(
        "DRIVER={ODBC Driver 18 for SQL Server};"
        "SERVER=localhost;"
        "DATABASE=Vehicle_management;"
        "Trusted_connection=yes;"
        "TrustServerCertificate=yes"
    )
@app.route('/araclar')
def araclar():
    # Arama kutusuna yazilan metin (bos ise tum araclar gelir)
    arama = request.args.get("q", "").strip()
    desen = f"%{arama}%"

    conn = baglan()
    cursor = conn.cursor()
    # JOIN ile model ve marka adlari getirilir.
    # ? isaretleri parametreli sorgudur, SQL injection'i onler.
    cursor.execute("""
        SELECT v.plate, b.name AS marka, m.name AS model,
               v.model_year, v.fuel_type, v.daily_price, v.status
        FROM Vehicles v
        JOIN VehicleModels m ON m.id = v.model_id
        JOIN VehicleBrands b ON b.id = m.brand_id
        WHERE v.plate LIKE ? OR b.name LIKE ? OR m.name LIKE ?
        ORDER BY v.plate
    """, (desen, desen, desen))
    satirlar = cursor.fetchall()
    conn.close()
    return render_template("araclar.html", araclar=satirlar, arama=arama)

if __name__ == '__main__':
    app.run(debug=True)