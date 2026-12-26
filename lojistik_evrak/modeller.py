"""Belge modelleri.

İki aşama var. HamBelge, belgede yazanı aynen taşır (hepsi metin). Belge ise
sayıya ve tarihe çevrilmiş hâlidir. Çevirme işi modele bırakılmaz: "1.240,00"
değerinin 1240 mı 1,24 mü olduğuna kod karar verir.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel

Tur = Literal["fatura", "irsaliye", "gumruk", "bilinmiyor"]
AYLAR = ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık"]


class HamKalem(BaseModel):
    aciklama: str
    miktar: str
    birim_fiyat: str | None = None
    tutar: str | None = None


class HamBelge(BaseModel):
    tur: Tur
    belge_no: str | None = None
    tarih: str | None = None
    sevkiyat_no: str | None = None
    gonderici: str | None = None
    gonderici_vkn: str | None = None
    alici: str | None = None
    kap_adedi: str | None = None
    brut_kg: str | None = None
    ara_toplam: str | None = None
    kdv: str | None = None
    genel_toplam: str | None = None
    kalemler: list[HamKalem] = []


class Kalem(BaseModel):
    aciklama: str
    miktar: Decimal | None
    birim_fiyat: Decimal | None = None
    tutar: Decimal | None = None


class Belge(BaseModel):
    tur: Tur
    belge_no: str | None = None
    tarih: date | None = None
    sevkiyat_no: str | None = None
    gonderici: str | None = None
    gonderici_vkn: str | None = None
    alici: str | None = None
    kap_adedi: Decimal | None = None
    brut_kg: Decimal | None = None
    ara_toplam: Decimal | None = None
    kdv: Decimal | None = None
    genel_toplam: Decimal | None = None
    kalemler: list[Kalem] = []


def sayi(s: str | None) -> Decimal | None:
    """Türkçe biçimli sayıyı çevirir: 1.240,50 -> 1240.50"""
    if not s:
        return None
    s = re.sub(r"[^\d.,-]", "", s)
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def tarih(s: str | None) -> date | None:
    if not s:
        return None
    try:
        if m := re.search(r"(\d{4})-(\d{2})-(\d{2})", s):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := re.search(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", s):
            return date(int(m[3]), int(m[2]), int(m[1]))
        if (m := re.search(r"(\d{1,2})\s+(\w+)\s+(\d{4})", s)) and m[2].lower() in AYLAR:
            return date(int(m[3]), AYLAR.index(m[2].lower()) + 1, int(m[1]))
    except ValueError:
        return None
    return None


def cevir(ham: HamBelge) -> Belge:
    def temiz(s: str | None) -> str | None:
        return (s or "").strip() or None

    return Belge(
        tur=ham.tur, belge_no=temiz(ham.belge_no), tarih=tarih(ham.tarih), sevkiyat_no=temiz(ham.sevkiyat_no),
        gonderici=temiz(ham.gonderici), gonderici_vkn=re.sub(r"\D", "", ham.gonderici_vkn or "") or None,
        alici=temiz(ham.alici), kap_adedi=sayi(ham.kap_adedi), brut_kg=sayi(ham.brut_kg),
        ara_toplam=sayi(ham.ara_toplam), kdv=sayi(ham.kdv), genel_toplam=sayi(ham.genel_toplam),
        kalemler=[Kalem(aciklama=k.aciklama.strip(), miktar=sayi(k.miktar), birim_fiyat=sayi(k.birim_fiyat),
                        tutar=sayi(k.tutar)) for k in ham.kalemler],
    )


def goster(deger: Any) -> str:
    """Formda gösterilecek Türkçe biçim. CEVIRICI ile geri çevrilebilir."""
    if deger is None:
        return ""
    if isinstance(deger, Decimal):
        return f"{deger:,f}".replace(",", "_").replace(".", ",").replace("_", ".")
    if isinstance(deger, date):
        return deger.strftime("%d.%m.%Y")
    if isinstance(deger, list):
        return "\n".join("; ".join(goster(x) for x in (k.aciklama, k.miktar, k.birim_fiyat, k.tutar)) for k in deger)
    return str(deger)


def _kalemler(s: str) -> list[Kalem]:
    kalemler = []
    for satir in filter(str.strip, s.splitlines()):
        h = [x.strip() for x in satir.split(";")] + [""] * 4
        kalemler.append(Kalem(aciklama=h[0], miktar=sayi(h[1]), birim_fiyat=sayi(h[2]), tutar=sayi(h[3])))
    return kalemler


CEVIRICI: dict[str, Callable[[str], Any]] = {
    **{a: lambda s: s or None for a in ("belge_no", "sevkiyat_no", "gonderici", "gonderici_vkn", "alici")},
    **{a: sayi for a in ("kap_adedi", "brut_kg", "ara_toplam", "kdv", "genel_toplam")},
    "tarih": tarih,
    "kalemler": _kalemler,
}
