"""Banka ekstresini okur: .xlsx ya da .csv.

Her bankanın dosyası farklıdır. Başlık satırı ilk 25 satırda aranır; tutar tek sütunda ya da
borç ve alacak diye iki sütunda olabilir.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from openpyxl import load_workbook

from .modeller import sayi, tarih

TARIH = ("işlem tarihi", "tarih", "valör")
ACIKLAMA = ("açıklama", "aciklama", "işlem açıklaması")
TUTAR = ("işlem tutarı", "tutar", "tutar (tl)")
BORC, ALACAK = ("borç", "borc", "çıkan"), ("alacak", "giren")


class EkstreHatasi(ValueError):
    pass


@dataclass(frozen=True)
class Hareket:
    tarih: date
    aciklama: str
    tutar: Decimal  # gelen para artı, giden para eksi


def _satirlar(ad: str, icerik: bytes) -> Iterator[tuple[Any, ...]]:
    if ad.lower().endswith(".xlsx"):
        try:
            return load_workbook(io.BytesIO(icerik), read_only=True, data_only=True).active.iter_rows(values_only=True)
        except Exception as e:  # openpyxl bozuk dosyada çok farklı hatalar verir
            raise EkstreHatasi("Excel dosyası açılamadı. Excel'de açıp yeniden kaydet.") from e
    try:
        metin = icerik.decode("utf-8-sig")
    except UnicodeDecodeError:
        metin = icerik.decode("cp1254", errors="replace")  # Türkçe Excel'in eski CSV biçimi
    ayrac = max(";\t,", key=metin[:3000].count)
    return (tuple(r) for r in csv.reader(io.StringIO(metin), delimiter=ayrac))


def _sutun(satir: list[str], adlar: tuple[str, ...]) -> int | None:
    return next((satir.index(a) for a in adlar if a in satir), None)


def _tutar(d: Any) -> Decimal:
    return Decimal(str(d)) if isinstance(d, int | float) else sayi(str(d or "")) or Decimal(0)


def ekstre_oku(ad: str, icerik: bytes) -> list[Hareket]:
    satirlar = _satirlar(ad, icerik)
    for _, satir in zip(range(25), satirlar, strict=False):
        baslik = [str(h or "").replace("İ", "i").replace("I", "ı").strip().lower() for h in satir]
        t, a, u = _sutun(baslik, TARIH), _sutun(baslik, ACIKLAMA), _sutun(baslik, TUTAR)
        b, c = _sutun(baslik, BORC), _sutun(baslik, ALACAK)
        if t is not None and a is not None and (u is not None or None not in (b, c)):
            break
    else:
        raise EkstreHatasi("Ekstrede tarih, açıklama ve tutar başlıkları bulunamadı")
    hareketler = []
    for no, satir in enumerate(satirlar, 1):
        satir = (*satir, *[None] * len(baslik))
        gun = satir[t].date() if isinstance(satir[t], datetime) else tarih(str(satir[t] or ""))
        tutar = _tutar(satir[u]) if u is not None else abs(_tutar(satir[c])) - abs(_tutar(satir[b]))
        if gun is None and not tutar:
            continue  # boş satır, ara toplam ya da dipnot
        if gun is None or not tutar:
            raise EkstreHatasi(f"Ekstrenin {no}. satırı okunamadı: {[h for h in satir if h]}")
        hareketler.append(Hareket(gun, str(satir[a] or "").strip(), tutar))
    if not hareketler:
        raise EkstreHatasi("Ekstrede hareket yok")
    return hareketler
