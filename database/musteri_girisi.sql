/* Musterilerin kendi hesabiyla giris yapabilmesi icin Users tablosu Customers tablosuna baglanir.
   customer_id dolu ise hesap musteridir, bos ise personeldir.
   Birden fazla calistirilabilir. */
USE Vehicle_management;
GO

IF COL_LENGTH('dbo.Users', 'customer_id') IS NULL
    ALTER TABLE dbo.Users ADD customer_id INT NULL
        CONSTRAINT FK_Users_Customers FOREIGN KEY REFERENCES dbo.Customers(id);
GO

/* Bir musterinin en fazla bir hesabi olur (personelde NULL oldugu icin filtreli index) */
SET QUOTED_IDENTIFIER ON;
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'UX_Users_customer_id')
    CREATE UNIQUE INDEX UX_Users_customer_id ON dbo.Users(customer_id) WHERE customer_id IS NOT NULL;
GO
