# Vehicle_Management

Araç ve filo yönetim sistemi (Veritabanı dersi dönem projesi). Hedef; araçlar, sürücüler, bakımlar, cezalar, sigorta ve kaskolar, evrak işlemleri, ödeme bilgileri, kullanıcı kayıtları ve izlenen rota gibi bilgilerin bir web arayüzünden takip edilmesidir.
## Kullanılan teknolojiler

- **Veritabanı:** Microsoft SQL Server
- **Backend:** Python, Flask
- **Veritabanı bağlantısı:** pyodbc (ham SQL, ORM kullanılmadı)
- **Arayüz:** HTML, Jinja2 şablonları, Bootstrap 5 ve Bootstrap Icons (CDN üzerinden, internet gerekir)

## Şu anki özellikler

- Kullanıcı girişi ve çıkışı (şifreler hash olarak saklanır)
- Rol bazlı yetki: `is_staff` olan kullanıcılar ekleme, düzenleme ve silme yapabilir; diğerleri yalnızca görüntüler
- Araç listesi (marka ve model bilgisi JOIN ile getirilir)
- Plaka, marka veya modele göre arama
- Araç ekleme, düzenleme ve silme (bağlı kaydı olan araç silinemez)
- Müşteri listesi ve arama, bireysel/kurumsal müşteri ekleme, düzenleme ve silme
- Müşteri detayında adresler (adres ekleme) ve kiralama sözleşmeleri
- Rezervasyon: müsait araç arama (çakışan sözleşme ve rezervasyon kontrolü), oluşturma, onay, iptal
- Teslim: onaylı rezervasyondan sözleşme ve sürücü kaydı (transaction)
- İade: km kontrolü, geç iadede ek gün ücreti, aracın tekrar müsait olması
- Sözleşme detayında kira, depozito ve depozito iadesi ödemeleri (kalan borçtan fazlası girilemez)
- Bakım kayıtları: toplam maliyet ve sonraki bakım tarihi/km'si veritabanında hesaplanır, yaklaşan ve geciken bakımlar süzülebilir
- Araç masrafları: ekleme, plaka ve türe göre süzme, toplam tutar
- Trafik cezaları: ceza tarihindeki sözleşme ve sürücüyle otomatik eşleşme, parçalı ödeme, itiraz durumu
- Raporlar: yıla göre gelir ve maliyet, araç kârlılığı, kategori ve müşteri özetleri, aylık grafik
- Özet sayfası: araç durumları, kiradaki araçlar, açık rezervasyonlar, ödenmemiş cezalar, sıradaki bakımlar
- Sol menülü, telefonda da kullanılabilen arayüz
- Sigorta ve kasko poliçeleri (aynı dönemde aynı türden ikinci poliçe girilemez), araç evrakları, süresi yaklaşanlar için özet uyarısı
- Rota kayıtları: çıkış, varış, km; mesafe veritabanında hesaplanır ve aracın güncel km'si ilerler

- Müşteri hesabı: e-posta ile kayıt ve giriş, müsait araç arayıp rezervasyon isteği gönderme, kendi rezervasyon ve kiralamalarını görme, onay bekleyen isteği iptal etme
- Müşteri hesabı personel sayfalarını açamaz; istekler "Bekliyor" olarak gelir, onay ve teslimi personel yapar (en fazla 3 bekleyen istek, çevrim içi ödeme yok)
- Giriş yapmadan araç arama: tarih, saat ve alış/iade şubesi seçilip müsait araçlar görülür; rezervasyon için giriş istenir
- Bireysel, kurumsal ve personel giriş sekmeleri; kurumsal kayıtta şirket adı ve vergi numarası
- Aynı hesap tek yerde açık kalır (yeni giriş eski oturumu kapatır); "beni hatırla" ve şifreyi göster/gizle
- Şifremi unuttum: e-postayla 1 saat geçerli, tek kullanımlık sıfırlama bağlantısı
- Veritabanı bütünlüğü: `TR_Reservations_cakisma` tetikleyicisi aynı aracın çakışan iki açık rezervasyonunu reddeder (hata 50001)
- Araç listesinde ve kiralama kartlarında model fotoğrafları (temsili; Wikimedia Commons, CC BY-SA lisanslı, yazarlar `static/araclar/kaynaklar.json` dosyasında)

## Kurulum

Gerekenler: SQL Server, "ODBC Driver 18 for SQL Server", Python 3.

1. SSMS'te sırasıyla `database/Vehicle_management_schema.sql`, `database/Vehicle_management_data__.sql`, `database/RentalPayments.sql`, `database/veri_duzeltme.sql`, `database/sema_guncelleme.sql`, `database/sigorta_evrak_rota.sql` `database/musteri_girisi.sql` ve `database/giris_guvenligi.sql` dosyalarını çalıştırın.

   Şifre sıfırlama e-postası için `mail_ayar.ornek.json` dosyasını `instance/mail_ayar.json` olarak kopyalayıp kendi SMTP bilgilerinizi yazın (Gmail için "uygulama şifresi"). `instance/` klasörü repoya girmez. Ayar yoksa bağlantı, uygulamanın çalıştığı terminale yazılır.
2. Python paketlerini kurun:
   ```
   pip install flask pyodbc
   ```
3. Giriş yapacağınız kullanıcının şifresini belirleyin (örnek kullanıcılar: `admin_demo`, `operator_demo`, `accounting_demo`):
   ```
   python sifre_ayarla.py
   ```
4. Uygulamayı başlatın:
   ```
   python app.py
   ```
5. Tarayıcıda http://127.0.0.1:5000 adresini açın.

Bağlantı ayarı `app.py` içindeki `baglan()` fonksiyonundadır (varsayılan: `localhost`, Windows kimlik doğrulaması).

## Dosya yapısı

| Dosya / klasör | Görevi |
|---|---|
| `app.py` | Flask uygulaması, sayfalar ve SQL sorguları |
| `templates/` | HTML şablonları (ortak düzen, giriş, araç, müşteri, rezervasyon, sözleşme, bakım, masraf, ceza, sigorta, evrak, rota, rapor ve özet sayfaları) |
| `static/stil.css` | Personel panelinin stili |
| `static/site.css`, `static/site/` | Müşteri sitesinin stili ve manzara/şehir fotoğrafları (Wikimedia Commons; yazar ve lisanslar `static/site/kaynaklar.json` dosyasında ve sayfa altında) |
| `database/` | Şema, veri ve tablo açıklamaları |
| `sifre_ayarla.py` | Kullanıcı şifresi belirleme |
| `baglanti_test.py` | Veritabanı bağlantı denemesi |

## Veritabanı

Depodaki SQL dosyaları 20 tablo oluşturur. Tabloların açıklamaları: [database/README.md](database/README.md).

## İlerleme günlüğü

| Tarih | Yapılanlar |
|---|---|
| 17–18.10.2026 | 16 tablolu veritabanı oluşturuldu, şema ve veri dosyaları yüklendi. Tabloların oluşturulması ve veri eklenmesi uzun süreceği için yapay zeka ile yapıldı. |
| 23.11.2026 | `app.py` ile veritabanı bağlantısı yapıldı, önce araç sayısı sorgulanarak kontrol edildi. `araclar.html` ile araç bilgileri web sayfasında gösterildi (V1). |
| 05.12.2026 | Marka ve model bilgisi JOIN ile eklendi, arama kutusu, araç ekleme/düzenleme/silme ve giriş sistemi yapıldı. Arayüz Bootstrap ile düzenlendi, müşteri sayfaları eklendi. Kodlamada yapay zeka desteği alındı. |
| 07.12.2026 | Rezervasyon ve kiralama sözleşmesi akışı (müsaitlik arama, onay, teslim, iade) ve araç formuna kategori alanı eklendi. Kira ödemeleri için `RentalPayments` tablosu ve sözleşme detay sayfası eklendi. Örnek verideki tutarsız rezervasyon durumları ve boş iade tarihleri `veri_duzeltme.sql` ile düzeltildi. Bakım, masraf ve trafik cezası sayfaları eklendi. Ceza kayıtlarının araç, sürücü ve tarihleri bağlı sözleşmelerle uyumlu hale getirildi. Raporlar sayfası eklendi. Rezervasyon kategorileri atanan araçla uyumlu hale getirildi. Arayüz sol menülü tasarıma geçirildi ve özet sayfası eklendi. Sigorta/kasko, evrak ve rota takibi için üç tablo ve sayfaları eklendi. Sıfırdan kurulumda süresi geçmiş sözleşmelerin ve yanlış "kirada" araçların kalması düzeltildi. Arayüz koyu temaya geçirildi, özet sayfasına filo durumu halka grafiği ve aylık gelir/maliyet grafiği eklendi, hata ve başarı mesajları ayrıldı, form alanlarının etiket eksikleri giderildi. Müşteri kaydı ve girişi, müşterinin rezervasyon isteği ve "Rezervasyonlarım" sayfaları eklendi; müşteri hesabına personel sayfaları kapatıldı. Yapay zeka desteği alındı. |
| 08.12.2026 | Filodaki yedi model için Wikimedia Commons'tan serbest lisanslı fotoğraflar, yazar ve lisans bilgisiyle eklendi. Yapay zeka desteği alındı. |
| 10.12.2026 | Girişsiz araç arama, bireysel/kurumsal/personel giriş sekmeleri, kurumsal kayıt, tek oturum, beni hatırla, şifreyi göster/gizle, e-postayla şifre sıfırlama ve çakışan rezervasyonu engelleyen veritabanı tetikleyicisi eklendi. Araç arama karşılama sayfası model vitrini, kiralama adımları ve şube listesiyle; giriş sayfaları görselli iki sütunlu düzenle yeniden tasarlandı. Ardından müşteri tarafı araç kiralama sitesi düzenine geçirildi: fotoğraflı slayt gösterisi, arama kutusu, filo kartları, şehir fotoğraflı şube listesi, sık sorulan sorular ve alt bilgi. Yapay zeka desteği alındı. |

## Planlananlar

- Sigorta, evrak ve rota tablolarına gerçek kayıtların girilmesi
