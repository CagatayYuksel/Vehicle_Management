/* MaintenanceRecords.total_cost sutununu hesaplanan sutun yapar (iscilik + parca).
   Turetilen deger elle yazilmadigi icin tutarsiz kalamaz. Veri dosyasindan SONRA calistirin.
   Sutun zaten hesaplaniyorsa hicbir sey yapmaz. */
USE Vehicle_management;
GO

SET XACT_ABORT ON;

IF COLUMNPROPERTY(OBJECT_ID('dbo.MaintenanceRecords'), 'total_cost', 'IsComputed') = 0
BEGIN
    BEGIN TRANSACTION;
    ALTER TABLE dbo.MaintenanceRecords DROP CONSTRAINT CK_MaintenanceRecords_costs, DF_MaintenanceRecords_total;
    ALTER TABLE dbo.MaintenanceRecords DROP COLUMN total_cost;
    ALTER TABLE dbo.MaintenanceRecords ADD total_cost AS (labor_cost + parts_cost) PERSISTED;
    ALTER TABLE dbo.MaintenanceRecords ADD CONSTRAINT CK_MaintenanceRecords_costs
        CHECK (labor_cost >= 0 AND parts_cost >= 0);
    COMMIT TRANSACTION;
END
GO
