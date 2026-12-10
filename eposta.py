"""E-posta gonderimi. Ayarlar instance/mail_ayar.json dosyasindan okunur; bu dosya repoya girmez."""
import json
import os
import smtplib
import ssl
from email.message import EmailMessage


def eposta_gonder(klasor, alici, konu, metin):
    """Gonderebilirse True. Ayar dosyasi yoksa iletiyi terminale yazar (yerel deneme icin)."""
    yol = os.path.join(klasor, "mail_ayar.json")
    if not os.path.exists(yol):
        print(f"\n--- E-POSTA AYARI YOK, ileti gonderilmedi ---\nAlici: {alici}\nKonu: {konu}\n{metin}\n---\n",
              flush=True)
        return False
    try:
        with open(yol, encoding="utf-8-sig") as dosya:
            ayar = json.load(dosya)
        ileti = EmailMessage()
        ileti["From"] = ayar.get("gonderen") or ayar["kullanici"]
        ileti["To"] = alici
        ileti["Subject"] = konu
        ileti.set_content(metin)
        with smtplib.SMTP(ayar["sunucu"], int(ayar.get("port", 587)), timeout=15) as sunucu:
            sunucu.starttls(context=ssl.create_default_context())
            sunucu.login(ayar["kullanici"], ayar["sifre"])
            sunucu.send_message(ileti)
        return True
    except (OSError, KeyError, ValueError, smtplib.SMTPException) as hata:
        print(f"E-posta gonderilemedi: {type(hata).__name__}: {hata}", flush=True)
        return False
