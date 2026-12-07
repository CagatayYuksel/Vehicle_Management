/* Ornek verideki tutarsizliklari duzeltir. Sema ve veri dosyalarindan sonra calistirin.
   Tekrar calistirilabilir: duzeltilmis veride hicbir satir degismez. */
USE Vehicle_management;
GO

SET NOCOUNT ON;
SET XACT_ABORT ON;   -- bir adim hata verirse hepsi geri alinir
BEGIN TRANSACTION;

-- 1) Sozlesmesi olan rezervasyon tamamlanmis demektir
UPDATE r SET status = 'COMPLETED'
FROM dbo.Reservations r
WHERE r.status <> 'COMPLETED'
  AND EXISTS (SELECT 1 FROM dbo.RentalContracts s WHERE s.reservation_id = r.id);

-- 2) Sozlesmesi olmadan "tamamlandi" gorunen veya iade tarihi gectigi halde acik kalan rezervasyon iptaldir
UPDATE r SET status = 'CANCELLED'
FROM dbo.Reservations r
WHERE (r.status = 'COMPLETED' OR (r.status IN ('PENDING', 'CONFIRMED') AND r.return_at < SYSDATETIME()))
  AND NOT EXISTS (SELECT 1 FROM dbo.RentalContracts s WHERE s.reservation_id = r.id);

-- 3a) Ornek veride suresi gecmis "aktif" sozlesmeler bitmis sayilir.
--     Tarih siniri: uygulamada sonradan acilan, gercekten gecikmis sozlesmelere dokunulmaz
UPDATE dbo.RentalContracts SET status = 'COMPLETED'
WHERE status = 'ACTIVE' AND end_at < '2026-11-01';

-- 3b) Aktif sozlesmesi olmayan arac "kirada" olamaz
UPDATE v SET status = 'AVAILABLE'
FROM dbo.Vehicles v
WHERE v.status = 'RENTED'
  AND NOT EXISTS (SELECT 1 FROM dbo.RentalContracts s WHERE s.vehicle_id = v.id AND s.status = 'ACTIVE');

-- 3) Bitmis sozlesmede iade tarihi bos olmaz: planlanan bitis alinir;
--    arac daha once yeniden kiralandiysa sonraki sozlesmenin baslangici alinir
UPDATE s SET actual_return_at = CASE WHEN n.sonraki < s.end_at THEN n.sonraki ELSE s.end_at END
FROM dbo.RentalContracts s
OUTER APPLY (SELECT MIN(x.start_at) AS sonraki FROM dbo.RentalContracts x
             WHERE x.vehicle_id = s.vehicle_id AND x.start_at > s.start_at) n
WHERE s.status <> 'ACTIVE' AND s.actual_return_at IS NULL;

-- 4) Sozlesmeye bagli cezanin tarihi kiralama donemi icinde olmali.
--    Disindaysa doneme cekilir; teblig, son odeme ve odeme tarihleri ayni gun sayisi kadar kayar
DECLARE @kayma TABLE (fine_id INT PRIMARY KEY, gun INT);

INSERT INTO @kayma (fine_id, gun)
SELECT f.id, DATEDIFF(DAY, f.fine_date, DATEADD(DAY, f.id % (DATEDIFF(DAY, a.ilk, a.son) + 1), a.ilk))
FROM dbo.TrafficFines f
JOIN (SELECT id, CAST(start_at AS DATE) AS ilk, CAST(COALESCE(actual_return_at, end_at) AS DATE) AS son
      FROM dbo.RentalContracts) a ON a.id = f.contract_id
WHERE f.fine_date NOT BETWEEN a.ilk AND a.son;

UPDATE p SET payment_date = DATEADD(DAY, k.gun, p.payment_date)
FROM dbo.FinePayments p JOIN @kayma k ON k.fine_id = p.fine_id;

UPDATE f SET fine_date = DATEADD(DAY, k.gun, f.fine_date),
             notification_date = DATEADD(DAY, k.gun, f.notification_date),
             payment_deadline = DATEADD(DAY, k.gun, f.payment_deadline)
FROM dbo.TrafficFines f JOIN @kayma k ON k.fine_id = f.id;

-- 5) Cezanin araci sozlesmedeki arac, surucusu o sozlesmenin surucusu olmali
UPDATE f SET vehicle_id = s.vehicle_id,
             driver_id = COALESCE(
                 (SELECT d.id FROM dbo.RentalContractDrivers d WHERE d.id = f.driver_id AND d.contract_id = s.id),
                 (SELECT TOP 1 d.id FROM dbo.RentalContractDrivers d
                  WHERE d.contract_id = s.id ORDER BY d.is_primary_driver DESC, d.id))   -- once asil surucu
FROM dbo.TrafficFines f
JOIN dbo.RentalContracts s ON s.id = f.contract_id
WHERE f.vehicle_id <> s.vehicle_id
   OR NOT EXISTS (SELECT 1 FROM dbo.RentalContractDrivers d WHERE d.id = f.driver_id AND d.contract_id = s.id);

-- 6) Sozlesmesi olmayan cezada surucu bilinemez
UPDATE dbo.TrafficFines SET driver_id = NULL WHERE contract_id IS NULL AND driver_id IS NOT NULL;

-- 7) Araci atanmis rezervasyonun kategorisi o aracin kategorisidir
UPDATE r SET vehicle_category_id = v.category_id
FROM dbo.Reservations r
JOIN dbo.Vehicles v ON v.id = r.vehicle_id
WHERE r.vehicle_category_id <> v.category_id;

COMMIT TRANSACTION;
GO
