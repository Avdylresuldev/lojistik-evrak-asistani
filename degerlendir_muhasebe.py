"""Muhasebe önerilerini ölçer: python degerlendir_muhasebe.py [--claude]

Aranan şey yüksek oran değil, "emin" denip yanlış yapılan işlemin olmaması.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from lojistik_evrak.muhasebe import GUVEN_ESIGI, ClaudeHesapci, KuralHesapci, eslestir
from ornek_muhasebe import ekstre_uret

SORULAR = Path(__file__).parent / "ornekler" / "muhasebe"


def hesap_olc(dosya: str, hesapci=None) -> dict:
    hesapci = hesapci or KuralHesapci()
    with (SORULAR / dosya).open(encoding="utf-8") as f:
        satirlar = list(csv.DictReader(f, delimiter=";"))
    s = {"toplam": len(satirlar), "emin": 0, "emin_yanlis": [], "oneri_dogru": 0}
    for x in satirlar:
        o = hesapci.oner(x["aciklama"])
        s["oneri_dogru"] += o.hesap == x["hesap"]
        if o.guven >= GUVEN_ESIGI:
            s["emin"] += 1
            if o.hesap != x["hesap"]:
                s["emin_yanlis"].append(f"{x['aciklama']} → {o.hesap}, doğrusu {x['hesap']}")
    return s


def banka_olc(adet: int = 200, tohumlar=range(5, 10)) -> dict:
    s = {"toplam": 0, "otomatik": 0, "otomatik_yanlis": [], "insana": 0, "oneri_dogru": 0}
    for tohum in tohumlar:
        acik, hareketler = ekstre_uret(adet, tohum)
        for aciklama, tutar, dogru in hareketler:
            e = eslestir(aciklama, tutar, acik)
            s["toplam"] += 1
            if e.kesin:
                s["otomatik"] += 1
                if sorted(e.faturalar) != dogru:
                    s["otomatik_yanlis"].append(f"{aciklama} {tutar} → {e.faturalar}, doğrusu {dogru}: {e.neden}")
            else:
                s["insana"] += 1
                s["oneri_dogru"] += sorted(e.faturalar) == dogru
            acik = [f for f in acik if f.id not in dogru]
    return s


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--claude", action="store_true", help="hesap önerisini Claude ile ölç (API anahtarı gerekir)")
    a = p.parse_args()
    for dosya in ("hesap_1.csv", "hesap_2.csv"):
        if (SORULAR / dosya).exists():
            h = hesap_olc(dosya, ClaudeHesapci() if a.claude else None)
            print(f"{dosya}: {h['toplam']} açıklamada öneri doğru {h['oneri_dogru']}, emin olduğu {h['emin']}, "
                  f"bunlarda yanlış {len(h['emin_yanlis'])}")
            print(*(f"  {x}" for x in h["emin_yanlis"]), sep="\n", end="\n" if h["emin_yanlis"] else "")
    b = banka_olc()
    print(f"Banka: {b['toplam']} hareketin {b['otomatik']} tanesi otomatik eşleşti, "
          f"yanlış {len(b['otomatik_yanlis'])}; insana kalan {b['insana']}, bunlarda öneri doğru {b['oneri_dogru']}")
    print(*(f"  {x}" for x in b["otomatik_yanlis"][:10]), sep="\n")
