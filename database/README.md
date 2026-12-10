# Database

Araç ve Filo Yönetimi projesinin SQL Server veritabanı dosyaları burada tutulur.
Toplamda veri tabanında 20 adet tablo oluşturulmuştur.


1 -	VehicleBrands	Araç markalarını tutar.
2 -	VehicleCategories	Araç sınıflarını ve kategorilerini tutar.
3 -	Locations	Şube, konum ve lokasyon bilgilerini tutar.
4 -	Customers	Müşteri bilgilerini tutar.
5 -	MaintenanceTypes	Bakım türlerini tanımlar.
6 -	VehicleModels	Araç marka ve model bilgilerini tutar.
7 -	CustomerAddresses	Müşterilerin adres bilgilerini tutar.
8 -	Vehicles	Araçların plaka, VIN, model ve diğer bilgilerini tutar.
9 -	Reservations	Araç rezervasyonlarını tutar.
10 -	RentalContracts	Araç kiralama sözleşmelerini tutar.
11 -	RentalContractDrivers	Kiralama sözleşmelerine bağlı sürücüleri tutar.
12 -	MaintenanceRecords	Araç bakım kayıtlarını tutar.
13 -	TrafficFines	Araçlarla ilişkili trafik cezalarını tutar.
14 -	FinePayments	Trafik cezası ödeme kayıtlarını tutar.
15 -	VehicleExpenses	Araçlara ait masraf kayıtlarını tutar.
16 -	Users	Giriş hesaplarını tutar. customer_id boşsa personel, doluysa o müşterinin hesabıdır (musteri_girisi.sql). session_token açık olan tek oturumu tutar (giris_guvenligi.sql; aynı dosya Reservations üzerine çakışma tetikleyicisi de ekler).
17 -	RentalPayments	Kira, depozito ve depozito iadesi ödemelerini tutar (RentalPayments.sql ile oluşturulur, hazır veri yoktur).
18 -	VehicleInsurances	Sigorta ve kasko poliçelerini tutar.
19 -	VehicleDocuments	Ruhsat, muayene, emisyon gibi araç evraklarını tutar.
20 -	VehicleTrips	Araçların rota (çıkış, varış, km) kayıtlarını tutar.

18-20 numaralı tablolar sigorta_evrak_rota.sql ile oluşturulur, hazır veri yoktur.
