"""Muhasebe bölümü için uydurma veri üretir: python ornek_muhasebe.py

ornekler/muhasebe altına gider faturası PDF'leri, önceki kayıtlar, cari kartlar ve banka ekstresi yazar.
`ekstre_uret` ölçüm içindir: doğru cevabı bilinen açık faturalar ve banka hareketleri döndürür.
"""

from __future__ import annotations

import csv
import random
from decimal import Decimal
from pathlib import Path

from lojistik_evrak.muhasebe import AcikFatura
from ornek_uret import bicim, ciz, font_yukle, vkn

SIRKET = "Örnek Lojistik A.Ş."
r0 = random.Random(3)
TEDARIKCI = {ad: (vkn(r0), gun) for ad, gun in [
    ("Numune Akaryakıt Ltd. Şti.", 15), ("Deneme Lastik San. Tic. Ltd. Şti.", 30), ("Hayali Kırtasiye", 30),
    ("Temsili Fuarcılık A.Ş.", 45), ("Varsayım Bilişim Ltd. Şti.", 30), ("Farazi Depoculuk A.Ş.", 7)]}
MUSTERI = {ad: (vkn(r0), gun) for ad, gun in [
    ("Örnek Dokuma A.Ş.", 30), ("Deneme Tekstil Ltd. Şti.", 45), ("Numune Makine San. A.Ş.", 30),
    ("Hayali Mobilya A.Ş.", 60)]}
YENI_FIRMA = ("Mavi Örnek Nakliyat Ltd. Şti.", vkn(r0))

# (yön, no, firma, tarih, açıklama, matrah, hesap): geçen aylarda onaylanmış kayıtlar
ONCEKI = [
    ("gelen", "NMA2026000000410", "Numune Akaryakıt Ltd. Şti.", "2026-11-12", "Motorin 1.800 lt", 97200, "740"),
    ("gelen", "FRZ2026000000088", "Farazi Depoculuk A.Ş.", "2026-12-01", "Aralık depo kirası", 65000, "740"),
    ("gelen", "NMA2026000000455", "Numune Akaryakıt Ltd. Şti.", "2026-12-04", "Motorin 2.100 lt", 113400, "740"),
    ("giden", "ORN2026000000201", "Hayali Mobilya A.Ş.", "2026-08-20", "Bursa-Ankara taşıma", 48000, "600"),
    ("giden", "ORN2026000000233", "Örnek Dokuma A.Ş.", "2026-10-15", "Bursa-İzmir taşıma", 36500, "600"),
    ("giden", "ORN2026000000260", "Numune Makine San. A.Ş.", "2026-11-10", "Gebze-Mersin taşıma", 72000, "600"),
    ("giden", "ORN2026000000271", "Deneme Tekstil Ltd. Şti.", "2026-11-18", "Bursa-İstanbul taşıma", 54000, "600"),
    ("giden", "ORN2026000000290", "Örnek Dokuma A.Ş.", "2026-12-02", "Bursa-İzmir taşıma", 36500, "600"),
    ("giden", "ORN2026000000295", "Numune Makine San. A.Ş.", "2026-12-05", "Gebze-Mersin taşıma", 68000, "600"),
    ("giden", "ORN2026000000299", "Deneme Tekstil Ltd. Şti.", "2026-12-08", "Bursa-İstanbul taşıma", 41000, "600"),
]
# Onay bekleyecek gider faturaları: (firma, no, tarih, kalemler, KDV oranı, alıcı)
GELEN = [
    ("Numune Akaryakıt Ltd. Şti.", "NMA2026000000501", "2026-12-16", [("Motorin", 1500, "54.00")], 20, SIRKET),
    ("Numune Akaryakıt Ltd. Şti.", "NMA2026000000512", "2026-12-18", [("AdBlue sıvısı", 400, "18.50")], 20, SIRKET),
    ("Deneme Lastik San. Tic. Ltd. Şti.", "DNL2026000000077", "2026-12-15",
     [("Çekici lastiği 315/80", 6, "14250.00")], 20, SIRKET),
    ("Temsili Fuarcılık A.Ş.", "TMS2026000000019", "2026-12-17", [("Lojistik fuarı stant kirası", 1, "42000.00")], 20,
     SIRKET),
    ("Varsayım Bilişim Ltd. Şti.", "VRS2026000000130", "2026-12-19", [("Dizüstü bilgisayar", 2, "38500.00")], 20,
     SIRKET),
    ("Hayali Kırtasiye", "HYL2026000000641", "2026-12-21", [("Toner", 4, "1850.00"), ("A4 kağıt", 20, "165.00")], 20,
     SIRKET),
    ("Numune Akaryakıt Ltd. Şti.", "NMA2026000000455", "2026-12-04", [("Motorin", 2100, "54.00")], 20, SIRKET),
    ("Farazi Depoculuk A.Ş.", "FRZ2026000000093", "2026-12-20", [("Forklift hizmeti", 8, "950.00")], 18, SIRKET),
    ("Hayali Kırtasiye", "HYL2026000000652", "2026-12-22", [("Dosya ve klasör", 50, "48.00")], 20,
     "Hayali Mobilya A.Ş."),
    (YENI_FIRMA[0], "MVO2026000000004", "2026-12-23", [("Taşeron nakliye hizmeti", 1, "31000.00")], 20, SIRKET),
]
BANKA = [
    ("2026-11-27", "GIDEN EFT NMA2026000000410 AKARYAKIT ODEMESI", "-116640.00"),
    ("2026-12-02", "GELEN HAVALE ORNEK DOKUMA A.S. CARI HESAP", "43800.00"),
    ("2026-12-08", "GIDEN EFT FARAZI DEPOCULUK ARALIK KIRA", "-78000.00"),
    ("2026-12-11", "GELEN EFT ORN2026000000260 NOLU FATURA", "86400.00"),
    ("2026-12-14", "GELEN EFT DENEME TEKSTIL LTD STI", "114000.00"),
    ("2026-12-17", "GELEN EFT ORN2026000000295 KISMI ODEME", "50000.00"),
    ("2026-12-18", "HAVALE UCRETI", "-24.50"),
    ("2026-12-21", "GELEN FAST HAYALI MOB ILYA SAN", "57600.00"),
    ("2026-12-22", "GELEN EFT AYSE K. IADE", "1250.00"),
]


def yaz(hedef: Path = Path("ornekler/muhasebe")) -> None:
    font_yukle()
    hedef.mkdir(parents=True, exist_ok=True)
    firmalar = TEDARIKCI | MUSTERI

    def csv_yaz(ad: str, baslik: str, satirlar: list) -> None:
        with (hedef / ad).open("w", encoding="utf-8", newline="") as f:
            csv.writer(f, delimiter=";", lineterminator="\n").writerows([baslik.split(";"), *satirlar])

    csv_yaz("cariler.csv", "vkn;ad;vade_gun", [(v, ad, gun) for ad, (v, gun) in firmalar.items()])
    csv_yaz("onceki.csv", "yon;no;vkn;tarih;aciklama;matrah;kdv;hesap",
            [(y, no, firmalar[f][0], t, a, m, m // 5, h) for y, no, f, t, a, m, h in ONCEKI])
    csv_yaz("banka.csv", "tarih;aciklama;tutar", [(t, a, bicim(Decimal(x))) for t, a, x in BANKA])
    for sira, (firma, no, gun, kalemler, oran, alici) in enumerate(GELEN, 1):
        satirlar = [{"aciklama": a, "miktar": str(m), "birim_fiyat": f, "tutar": str(m * Decimal(f))}
                    for a, m, f in kalemler]
        ara = sum(Decimal(k["tutar"]) for k in satirlar)
        kdv = ara * oran / 100
        ciz(hedef / f"gider_{sira:02d}.pdf", "fatura", "A", {
            "belge_no": no, "tarih": gun, "gonderici": firma, "alici": alici, "kalemler": satirlar,
            "gonderici_vkn": YENI_FIRMA[1] if firma == YENI_FIRMA[0] else firmalar[firma][0],
            "ara_toplam": str(ara), "kdv": str(kdv), "genel_toplam": str(ara + kdv)}, para="TL")


ILK = ["Çınar", "Yıldız", "Doruk", "Ilgaz", "Güneş", "Şafak", "Menekşe", "Kuzey", "Ömür", "Bereket"]
IKINCI = ["Tekstil", "Gıda", "Makine", "Mobilya", "Plastik", "Kimya"]
EK = ["A.Ş.", "Ltd. Şti.", "San. ve Tic. A.Ş.", "Dış Tic. Ltd. Şti."]


def ekstre_uret(adet: int = 200, tohum: int = 7) -> tuple[list[AcikFatura], list[tuple[str, int, list[int]]]]:
    """(açık faturalar, [(banka açıklaması, tutar, doğru fatura id'leri)]).

    Bilerek zor: tutarların yarısı 12 fiyatlık tarifeden gelir, yani farklı firmalarda aynı tutar sık görülür.
    Firma adları birbirine benzer (Çınar Tekstil, Çınar Gıda) ve banka adı kısaltır.
    """
    r = random.Random(tohum)
    firmalar = r.sample([f"{a} {b} {c}" for a in ILK for b in IKINCI for c in EK], 40)
    tarife = [r.randint(100, 900) * 10000 for _ in range(12)]

    def fiyat() -> int:
        return r.choice(tarife) if r.random() < 0.5 else r.randint(50000, 9999999)

    acik = []
    for i in range(1, adet + 1):
        f = r.choice(firmalar)
        acik.append(AcikFatura(i, f"ORN2026{i:09d}", f, fiyat()))
    kalan, hareketler = acik[:], []

    def banka_adi(ad: str) -> str:
        duz = ad.replace("ı", "i").translate(str.maketrans("çğöşüÇĞİÖŞÜ", "cgosuCGIOSU")).upper()
        return duz[:r.choice([14, 20, 40])]

    while len(kalan) > adet // 4:
        f = kalan[0] if r.random() < 0.6 else r.choice(kalan)
        tip = r.choices(["no", "ad", "tutar", "eksik", "ikili", "baska"], [35, 32, 6, 9, 10, 8])[0]
        grup = [f]
        if tip == "ikili":
            grup = [x for x in kalan if x.cari == f.cari][:2]
        tutar = sum(x.kalan for x in grup)
        aciklama = {"no": f"GELEN EFT {f.no} FATURA ODEMESI", "ad": f"GELEN HAVALE {banka_adi(f.cari)}",
                    "tutar": "GELEN EFT ODEME", "eksik": f"GELEN EFT {f.no} KISMI",
                    "ikili": f"FAST {banka_adi(f.cari)}",
                    "baska": f"GELEN HAVALE {banka_adi(r.choice(firmalar))} AVANS"}[tip]
        if tip == "eksik":
            tutar = tutar * r.randint(30, 80) // 100
        if tip == "baska":
            grup, tutar = [], fiyat()
        hareketler.append((aciklama, tutar, sorted(x.id for x in grup)))
        kalan = [x for x in kalan if x not in grup]
    return acik, hareketler


if __name__ == "__main__":
    yaz()
    print("Yazıldı: ornekler/muhasebe")
