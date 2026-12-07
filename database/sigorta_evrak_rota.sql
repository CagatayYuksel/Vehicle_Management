/* Sigorta/kasko, arac evraki ve rota takibi tablolari. Sema dosyasindan sonra calistirin.
   Tablolar bos olusur; kayitlar arayuzden girilir. Tekrar calistirilabilir. */
USE Vehicle_management;
GO

IF OBJECT_ID('dbo.VehicleInsurances', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.VehicleInsurances (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_VehicleInsurances PRIMARY KEY,
        vehicle_id INT NOT NULL,
        insurance_type NVARCHAR(20) NOT NULL,
        company NVARCHAR(100) NOT NULL,
        policy_number NVARCHAR(50) NOT NULL,
        start_date DATE NOT NULL,
        end_date DATE NOT NULL,
        premium DECIMAL(12,2) NOT NULL,
        CONSTRAINT FK_VehicleInsurances_Vehicles FOREIGN KEY (vehicle_id) REFERENCES dbo.Vehicles(id),
        CONSTRAINT UQ_VehicleInsurances_policy UNIQUE (company, policy_number),
        CONSTRAINT CK_VehicleInsurances_type CHECK (insurance_type IN (N'TRAFIK', N'KASKO')),
        CONSTRAINT CK_VehicleInsurances_dates CHECK (end_date > start_date),
        CONSTRAINT CK_VehicleInsurances_premium CHECK (premium > 0)
    );
    CREATE INDEX IX_VehicleInsurances_vehicle ON dbo.VehicleInsurances(vehicle_id);
END
GO

IF OBJECT_ID('dbo.VehicleDocuments', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.VehicleDocuments (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_VehicleDocuments PRIMARY KEY,
        vehicle_id INT NOT NULL,
        document_type NVARCHAR(30) NOT NULL,
        document_number NVARCHAR(50) NULL,
        issue_date DATE NOT NULL,
        expiry_date DATE NULL,            -- ruhsat gibi suresiz belgelerde bos
        notes NVARCHAR(500) NULL,
        CONSTRAINT FK_VehicleDocuments_Vehicles FOREIGN KEY (vehicle_id) REFERENCES dbo.Vehicles(id),
        CONSTRAINT CK_VehicleDocuments_type CHECK (document_type IN (N'RUHSAT', N'MUAYENE', N'EMISYON', N'DIGER')),
        CONSTRAINT CK_VehicleDocuments_dates CHECK (expiry_date IS NULL OR expiry_date > issue_date)
    );
    CREATE INDEX IX_VehicleDocuments_vehicle ON dbo.VehicleDocuments(vehicle_id);
END
GO

IF OBJECT_ID('dbo.VehicleTrips', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.VehicleTrips (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_VehicleTrips PRIMARY KEY,
        vehicle_id INT NOT NULL,
        trip_date DATE NOT NULL,
        origin NVARCHAR(100) NOT NULL,
        destination NVARCHAR(100) NOT NULL,
        start_km INT NOT NULL,
        end_km INT NOT NULL,
        distance_km AS (end_km - start_km) PERSISTED,   -- turetilen deger elle yazilmaz
        purpose NVARCHAR(200) NULL,
        CONSTRAINT FK_VehicleTrips_Vehicles FOREIGN KEY (vehicle_id) REFERENCES dbo.Vehicles(id),
        CONSTRAINT CK_VehicleTrips_km CHECK (start_km >= 0 AND end_km >= start_km)
    );
    CREATE INDEX IX_VehicleTrips_vehicle ON dbo.VehicleTrips(vehicle_id);
END
GO
