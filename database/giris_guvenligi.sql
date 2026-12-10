-- musteri_girisi.sql dosyasindan SONRA calistirin. Tekrar calistirmak guvenlidir.
USE Vehicle_management;
GO

-- Ayni hesap tek yerde acik kalsin: gecerli oturumun anahtari burada tutulur.
IF COL_LENGTH('dbo.Users', 'session_token') IS NULL
    ALTER TABLE dbo.Users ADD session_token NVARCHAR(64) NULL;
GO

-- Butunluk kurali: bir aracin tarihleri cakisan iki acik rezervasyonu olamaz.
-- READCOMMITTEDLOCK: diger oturum henuz onaylamadiysa (commit) beklenir, sonra kontrol edilir.
CREATE OR ALTER TRIGGER dbo.TR_Reservations_cakisma
ON dbo.Reservations
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (
        SELECT 1
        FROM inserted i
        JOIN dbo.Reservations r WITH (READCOMMITTEDLOCK)
          ON r.vehicle_id = i.vehicle_id AND r.id <> i.id
         AND r.pickup_at < i.return_at AND r.return_at > i.pickup_at
        WHERE i.status IN (N'PENDING', N'CONFIRMED')
          AND r.status IN (N'PENDING', N'CONFIRMED'))
        THROW 50001, N'Bu araç seçilen tarihlerde başka bir rezervasyonda.', 1;
END;
GO
