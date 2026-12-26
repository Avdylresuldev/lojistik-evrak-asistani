"""Çalışan programı dışarıdan dener: kurar, belge bırakır, hatanın bulunup düzeldiğini görür.

python tests/kurulum_dene.py             ilk kurulum
python tests/kurulum_dene.py --tekrar    yeniden başlatınca kayıtlar duruyor mu?

GitHub Actions bunu temiz Windows, Mac ve Linux makinelerinde çalıştırır. Ek kütüphane istemez.
"""

import http.cookiejar
import os
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ADRES = "http://127.0.0.1:5001"
ORNEK = Path(__file__).parent.parent / "ornekler"
HESAP = {"ad": "deneme", "parola": "yalnizca-deneme-icin"}
acici = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def iste(yol: str, form: dict | None = None, dosyalar: list[Path] | None = None) -> str:
    veri, baslik = None, {}
    if dosyalar:
        sinir = uuid.uuid4().hex
        baslangic = f'--{sinir}\r\nContent-Disposition: form-data; name="dosya"; filename='
        parcalar = [f'{baslangic}"{d.name}"\r\n\r\n'.encode() + d.read_bytes() + b"\r\n" for d in dosyalar]
        veri = b"".join(parcalar) + f"--{sinir}--\r\n".encode()
        baslik = {"Content-Type": f"multipart/form-data; boundary={sinir}"}
    elif form is not None:
        veri = urllib.parse.urlencode(form).encode()
    with acici.open(urllib.request.Request(ADRES + yol, veri, baslik), timeout=60) as y:
        return y.read().decode("utf-8", errors="replace")


def bekle(saniye: int = 240) -> None:
    son = time.monotonic() + saniye
    while time.monotonic() < son:
        try:
            iste("/saglik")
            return
        except OSError:
            time.sleep(1)
    sys.exit("Program açılmadı")


if __name__ == "__main__":
    bekle()
    if "--tekrar" in sys.argv:
        iste("/giris", HESAP)
        assert "Yapılacak iş yok" in iste("/"), "kayıtlar kaybolmuş"
        sys.exit(print("Yeniden başlatınca kayıtlar duruyor"))
    iste("/kurulum", {**HESAP, "parola2": HESAP["parola"], "kurum": "Deneme Lojistik",
                      "kod": os.environ["KURULUM_KODU"]})
    sayfa = iste("/yukle", dosyalar=[ORNEK / f"SVK-5002_{t}.pdf" for t in ("fatura", "irsaliye", "gumruk")])
    assert "Ağırlık belgelerde 50 kg farklı" in sayfa, "hata bulunamadı"
    assert "Yapılacak iş yok" in iste("/yukle", dosyalar=[ORNEK / "duzeltilmis" / "SVK-5002_gumruk.pdf"])
    print("Kuruldu, hatayı buldu, düzeltilmiş belgeyi kabul etti")
