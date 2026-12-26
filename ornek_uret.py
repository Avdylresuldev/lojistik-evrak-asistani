"""Uydurma sevkiyat belgeleri üretir: python ornek_uret.py

Her sevkiyat için fatura, irsaliye ve gümrük beyannamesi yazar. İki şablon vardır
(A ve B: etiketler, tarih biçimi ve sütun sırası farklı). Belgelerin bir kısmına bilerek
hata konur. Doğru cevaplar cevaplar.json dosyasına yazılır.
"""

from __future__ import annotations

import argparse
import json
import os
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from lojistik_evrak.dogrulama import vkn_gecerli
from lojistik_evrak.modeller import AYLAR

# Türkçe karakter içeren herhangi bir TTF olur; PDF_FONT ile de verilebilir.
FONTLAR = [os.environ.get("PDF_FONT", ""), "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
           "C:/Windows/Fonts/arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"]
FIRMALAR = ["Örnek Dokuma A.Ş.", "Deneme Tekstil Ltd. Şti.", "Numune Makine San. A.Ş.", "Hayali Mobilya A.Ş."]
ALICILAR = ["Muster Handel GmbH", "Exemple Distribution SARL", "Sample Retail BV"]
MALLAR = ["Pamuklu kumaş", "Çelik bağlantı parçası", "Ahşap sandalye", "Polyester iplik", "Rulman takımı",
          "Metal raf ünitesi"]
BASLIK = {"fatura": "FATURA", "irsaliye": "SEVK İRSALİYESİ", "gumruk": "GÜMRÜK BEYANNAMESİ (ÖRNEK)"}
NO_ADI = {"fatura": "Fatura No", "irsaliye": "İrsaliye No", "gumruk": "Beyanname No"}


def bicim(d: Decimal) -> str:
    return f"{d:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def vkn(r: random.Random) -> str:
    while True:
        s = str(r.randint(10**9, 10**10 - 1))
        if vkn_gecerli(s):
            return s


def ciz(yol: Path, tur: str, sablon: str, v: dict, para: str = "EUR") -> None:
    c = canvas.Canvas(str(yol), pagesize=A4, invariant=1)
    c.setFont("Belge", 16)
    c.drawString(50, 790, BASLIK[tur])
    c.setFont("Belge", 10)
    y = 755
    gun = date.fromisoformat(v["tarih"])
    if sablon == "A":
        sevkiyat = [("Sevkiyat No", v["sevkiyat_no"])] if "sevkiyat_no" in v else []
        ust = [(NO_ADI[tur], v["belge_no"]), ("Tarih", gun.strftime("%d.%m.%Y")), *sevkiyat,
               ("Gönderici", v["gonderici"]), ("Gönderici VKN", v["gonderici_vkn"]), ("Alıcı", v["alici"])]
    else:
        ust = [("Belge numarası", v["belge_no"]),
               ("Düzenlenme", f"{gun.day} {AYLAR[gun.month - 1].capitalize()} {gun.year}"),
               ("Dosya referansı", v["sevkiyat_no"]), ("Yükleyen firma", v["gonderici"]),
               ("Vergi kimlik", v["gonderici_vkn"]), ("Teslim alan", v["alici"])]
    for ad, deger in ust:
        c.drawString(50, y, f"{ad}: {deger}")
        y -= 17
    y -= 15
    fatura = tur == "fatura"
    if sablon == "A":
        sutunlar, basliklar = [50, 260, 350, 450], ["Mal Tanımı", "Miktar", "Birim Fiyat", "Tutar"]
        anahtarlar = ["aciklama", "miktar", "birim_fiyat", "tutar"]
    else:
        sutunlar, basliklar = [50, 130, 350, 450], ["Adet", "Ürün", "Fiyat", "Toplam"]
        anahtarlar = ["miktar", "aciklama", "birim_fiyat", "tutar"]
    son = 4 if fatura else 2
    for x, ad in list(zip(sutunlar, basliklar, strict=True))[:son]:
        c.drawString(x, y, ad)
    y -= 5
    c.line(50, y, 540, y)
    y -= 15
    for k in v["kalemler"]:
        for x, a in list(zip(sutunlar, anahtarlar, strict=True))[:son]:
            c.drawString(x, y, k[a] if a in ("aciklama", "miktar") else bicim(Decimal(k[a])))
        y -= 17
    y -= 15
    alt = []
    if v.get("kap_adedi"):
        alt += [("Kap Adedi" if sablon == "A" else "Koli", v["kap_adedi"]),
                ("Brüt Ağırlık (kg)" if sablon == "A" else "Ağırlık brüt", bicim(Decimal(v["brut_kg"])))]
    if fatura:
        adlar = ("Ara Toplam", "KDV", "Genel Toplam") if sablon == "A" else ("Net tutar", "Vergi", "Ödenecek")
        alt += [(ad, f"{bicim(Decimal(v[a]))} {para}")
                for ad, a in zip(adlar, ("ara_toplam", "kdv", "genel_toplam"), strict=True)]
    for ad, deger in alt:
        c.drawString(50, y, f"{ad}: {deger}")
        y -= 17
    c.setFont("Belge", 7)
    c.drawString(50, 40, "Bu belge yazılım denemesi için üretilmiştir, gerçek bir işleme ait değildir.")
    c.save()


def font_yukle() -> None:
    if "Belge" in pdfmetrics.getRegisteredFontNames():
        return
    font = next((f for f in FONTLAR if f and Path(f).exists()), None)
    if font is None:
        raise FileNotFoundError("TTF font bulunamadı. PDF_FONT ortam değişkenine bir .ttf yolu yazın.")
    pdfmetrics.registerFont(TTFont("Belge", font))


def uret(adet: int, hedef: Path, tohum: int = 11, hata_orani: float = 0.25,
         hatalar: list[str | None] | None = None) -> list[dict]:
    """hatalar: her sevkiyata konacak hata elle seçilir (örnek klasörü için)."""
    font_yukle()
    r = random.Random(tohum)
    hedef.mkdir(parents=True, exist_ok=True)
    cevaplar = []
    for i in range(adet):
        no = f"SVK-{5001 + i}"
        sablon = "B" if i % 4 == 3 else "A"
        kalemler = []
        for mal in r.sample(MALLAR, r.randint(1, 4)):
            miktar, fiyat = r.randint(5, 400), Decimal(r.randint(150, 25000)) / 100
            kalemler.append({"aciklama": mal, "miktar": str(miktar), "birim_fiyat": str(fiyat),
                             "tutar": str(miktar * fiyat)})
        ara = sum(Decimal(k["tutar"]) for k in kalemler)
        kdv = Decimal("0.00")  # alıcı yurt dışında: ihracat teslimi KDV'den istisnadır
        ortak = {"sevkiyat_no": no, "gonderici": r.choice(FIRMALAR), "gonderici_vkn": vkn(r),
                 "alici": r.choice(ALICILAR), "kalemler": kalemler, "kap_adedi": str(r.randint(4, 90)),
                 "brut_kg": str(Decimal(r.randint(20000, 2200000)) / 100)}
        gun = date(2026, 12, 1) + timedelta(days=r.randint(0, 20))
        hata = r.choice(["toplam", "vkn", "agirlik"]) if r.random() < hata_orani else None
        hata = hatalar[i] if hatalar else hata
        for tur, on_ek, gecikme in (("fatura", "FTR", 0), ("irsaliye", "IRS", 1), ("gumruk", "BYN", 2)):
            v = {**ortak, "tur": tur, "belge_no": f"{on_ek}2026{i + 1:09d}",
                 "tarih": (gun + timedelta(days=gecikme)).isoformat()}
            if tur == "fatura":
                v |= {"ara_toplam": str(ara), "kdv": str(kdv), "genel_toplam": str(ara + kdv)}
                v.pop("kap_adedi"), v.pop("brut_kg")
                if hata == "toplam":
                    v["genel_toplam"] = str(ara + kdv + 100)
                if hata == "vkn":
                    v["gonderici_vkn"] = v["gonderici_vkn"][:9] + str((int(v["gonderici_vkn"][9]) + 1) % 10)
            if tur == "gumruk" and hata == "agirlik":
                v["brut_kg"] = str(Decimal(v["brut_kg"]) + 50)
            dosya = f"{no}_{tur}.pdf"
            ciz(hedef / dosya, tur, sablon, v)
            cevaplar.append({"dosya": dosya, "sablon": sablon, "hata": hata, **v})
    (hedef / "cevaplar.json").write_text(json.dumps(cevaplar, ensure_ascii=False, indent=1), encoding="utf-8")
    return cevaplar


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--hedef", type=Path, default=Path("ornekler"))
    p.add_argument("--tohum", type=int, default=11)
    a = p.parse_args()
    # Her hata türünden bir örnek, programın tanımadığı bir şablon (4.), bir temiz ve bir eksik sevkiyat (6.)
    uret(6, a.hedef, a.tohum, hatalar=["vkn", "agirlik", "toplam", None, None, None])
    for ad in ("SVK-5006_irsaliye.pdf", "cevaplar.json"):
        (a.hedef / ad).unlink()
    # Düzeltme akışını göstermek için: SVK-5002 beyannamesinin doğru ağırlıklı hâli
    uret(2, a.hedef / "duzeltilmis", a.tohum, hatalar=[None, None])
    for yol in (a.hedef / "duzeltilmis").iterdir():
        if yol.name != "SVK-5002_gumruk.pdf":
            yol.unlink()
    print(f"{len(list(a.hedef.glob('*.pdf')))} belge yazıldı: {a.hedef}")
