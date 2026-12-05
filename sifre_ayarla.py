"""Bir kullanicinin sifresini belirler.  Kullanim: python sifre_ayarla.py

Sifre repoya yazilmaz; klavyeden alinir ve veritabaninda yalnizca hash'i saklanir.
"""
from getpass import getpass

from werkzeug.security import generate_password_hash

from app import calistir, sorgula

if __name__ == "__main__":
    kullanici_adi = input("Kullanıcı adı: ").strip()
    if not sorgula("SELECT id FROM Users WHERE username = ?", (kullanici_adi,)):
        raise SystemExit("Böyle bir kullanıcı yok.")
    sifre = getpass("Yeni şifre (yazarken görünmez): ")
    if len(sifre) < 8:
        raise SystemExit("Şifre en az 8 karakter olmalı.")
    if sifre != getpass("Yeni şifre (tekrar): "):
        raise SystemExit("Şifreler aynı değil.")
    calistir("UPDATE Users SET password_hash = ? WHERE username = ?",
             (generate_password_hash(sifre), kullanici_adi))
    print("Şifre güncellendi.")
