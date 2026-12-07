/* Kira odemeleri tablosu. Sema ve veri dosyalarindan sonra calistirin.
   Tablo zaten varsa hicbir sey yapmaz. */
USE Vehicle_management;
GO

IF OBJECT_ID('dbo.RentalPayments', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.RentalPayments (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_RentalPayments PRIMARY KEY,
        contract_id INT NOT NULL,
        payment_type NVARCHAR(20) NOT NULL,
        amount DECIMAL(12,2) NOT NULL,
        payment_date DATE NOT NULL,
        payment_method NVARCHAR(30) NOT NULL,
        transaction_reference NVARCHAR(100) NULL,
        CONSTRAINT FK_RentalPayments_Contracts FOREIGN KEY (contract_id) REFERENCES dbo.RentalContracts(id),
        CONSTRAINT CK_RentalPayments_type CHECK (payment_type IN (N'DEPOSIT', N'RENTAL', N'REFUND')),
        CONSTRAINT CK_RentalPayments_amount CHECK (amount > 0),
        CONSTRAINT CK_RentalPayments_method CHECK (payment_method IN (N'CASH', N'CREDIT_CARD', N'BANK_TRANSFER'))
    );
    CREATE INDEX IX_RentalPayments_contract ON dbo.RentalPayments(contract_id);
END
GO
