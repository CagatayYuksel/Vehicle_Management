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

-- 3) Bitmis sozlesmede iade tarihi bos olmaz: planlanan bitis alinir;
--    arac daha once yeniden kiralandiysa sonraki sozlesmenin baslangici alinir
UPDATE s SET actual_return_at = CASE WHEN n.sonraki < s.end_at THEN n.sonraki ELSE s.end_at END
FROM dbo.RentalContracts s
OUTER APPLY (SELECT MIN(x.start_at) AS sonraki FROM dbo.RentalContracts x
             WHERE x.vehicle_id = s.vehicle_id AND x.start_at > s.start_at) n
WHERE s.status <> 'ACTIVE' AND s.actual_return_at IS NULL;

COMMIT TRANSACTION;
GO
