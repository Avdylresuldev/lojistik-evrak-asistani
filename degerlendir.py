"""Çıkarma kalitesini ölçer: python degerlendir.py [--adet 60] [--claude]

En önemli satır sonuncusu: insana sorulmadan geçen belgelerde yanlış alan var mı?
"""

from __future__ import annotations

import argparse
import tempfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from lojistik_evrak import Belge, ClaudeCikarici, Depo, KuralCikarici
from ornek_uret import uret

SAYILAR = ("kap_adedi", "brut_kg", "ara_toplam", "kdv", "genel_toplam")
METINLER = ("belge_no", "sevkiyat_no", "gonderici", "gonderici_vkn", "alici")


def alan_dogru(belge: Belge, dogru: dict) -> dict[str, bool]:
    s = {a: getattr(belge, a) == Decimal(dogru[a]) for a in SAYILAR if a in dogru}
    s |= {a: getattr(belge, a) == dogru[a] for a in METINLER}
    s["tarih"] = str(belge.tarih) == dogru["tarih"]
    s["kalemler"] = [(k.aciklama, k.miktar) for k in belge.kalemler] == [
        (k["aciklama"], Decimal(k["miktar"])) for k in dogru["kalemler"]]
    return s


def olc(adet: int = 60, cikarici=None, tohum: int = 42) -> dict:
    cikarici = cikarici or KuralCikarici()
    depo, alan, oto = Depo(), defaultdict(list), {"gecen": 0, "gecende_yanlis": 0, "toplam": 0}
    with tempfile.TemporaryDirectory() as t:
        cevaplar = uret(adet, Path(t), tohum)
        for c in cevaplar:
            kimlik, _ = depo.isle(c["dosya"], (Path(t) / c["dosya"]).read_bytes(), cikarici)
            kayit = depo.getir(kimlik)
            dogru = alan_dogru(kayit["belge"], c)
            alan[c["sablon"]] += dogru.values()
            oto["toplam"] += 1
            if kayit["durum"] == "otomatik":
                oto["gecen"] += 1
                oto["gecende_yanlis"] += not all(dogru.values())
    sevkiyat = {s["no"]: s for s in depo.sevkiyatlar()}
    hatali = {c["sevkiyat_no"] for c in cevaplar if c["hata"] and c["sablon"] == "A"}
    temiz = {c["sevkiyat_no"] for c in cevaplar if not c["hata"] and c["sablon"] == "A"}

    def isaretli(no: str) -> bool:
        s = sevkiyat.get(no)
        return s is not None and bool(s["sorunlar"] or any(b["sorunlar"] for b in s["belgeler"]))

    return {"alan": {k: sum(v) / len(v) for k, v in sorted(alan.items())}, **oto,
            "hatali": len(hatali), "yakalanan": sum(map(isaretli, hatali)),
            "temiz": len(temiz), "bos_alarm": sum(map(isaretli, temiz))}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--adet", type=int, default=60, help="sevkiyat sayısı (her biri 3 belge)")
    p.add_argument("--claude", action="store_true", help="Claude ile ölç (API anahtarı ve ücret gerekir)")
    a = p.parse_args()
    s = olc(a.adet, ClaudeCikarici() if a.claude else None)
    for sablon, oran in s["alan"].items():
        print(f"Şablon {sablon}: alanların {oran:.1%} kadarı doğru")
    print(f"Hatalı sevkiyat yakalama (şablon A): {s['yakalanan']}/{s['hatali']}, "
          f"boş alarm {s['bos_alarm']}/{s['temiz']}")
    print(f"İnsansız geçen belge: {s['gecen']}/{s['toplam']}, bunlarda yanlış okunan: {s['gecende_yanlis']}")
