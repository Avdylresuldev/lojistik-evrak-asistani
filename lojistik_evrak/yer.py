"""Okunan değerin PDF'te nerede yazdığını bulur ve sayfayı resme çevirir.

Hatayı belgenin üstünde göstermek için gerekir. Yer, sayfanın 0 ile 1 arasında oranı olarak saklanır;
böylece resim hangi boyda gösterilirse gösterilsin işaret doğru yere düşer.
"""

from __future__ import annotations

import io
import re
import threading
from typing import Any

import pypdfium2 as pdfium
from pydantic import BaseModel

from .modeller import HamBelge
from .vt import KayitYok

KILIT = threading.Lock()  # PDFium aynı anda iki iş parçacığından çağrılamaz
# Aynı sayı belgede birkaç kez geçebilir; satırında bu kelimelerden biri olan seçilir.
SATIR_KELIMESI = {
    "belge_no": r"no|numara", "tarih": r"tarih|düzenlen", "sevkiyat_no": r"sevkiyat|referans|dosya",
    "gonderici": r"gönderici|yükleyen|satıcı", "gonderici_vkn": r"vkn|vergi", "alici": r"alıcı|alan|sayın",
    "kap_adedi": r"kap|koli|paket", "brut_kg": r"brüt|ağırlık", "ara_toplam": r"ara|net|matrah", "kdv": r"kdv|vergi",
    "genel_toplam": r"genel|ödenecek",
}


class Yer(BaseModel):
    sayfa: int
    x: float
    y: float
    en: float
    boy: float
    oran: float  # sayfanın boyu / eni


def _bul(belge: pdfium.PdfDocument, aranan: str, kelime: str = "") -> Yer | None:
    ilk = None
    for no in range(len(belge)):
        sayfa = belge[no]
        en, boy = sayfa.get_size()
        metin = sayfa.get_textpage()
        arama = metin.search(aranan, match_case=True)
        while bulunan := arama.get_next():
            kutular = [metin.get_rect(i) for i in range(metin.count_rects(*bulunan))]
            if not kutular:
                continue
            sol, alt = min(k[0] for k in kutular), min(k[1] for k in kutular)
            sag, ust = max(k[2] for k in kutular), max(k[3] for k in kutular)
            yer = Yer(sayfa=no, x=sol / en, y=1 - ust / boy, en=(sag - sol) / en, boy=(ust - alt) / boy, oran=boy / en)
            satir = metin.get_text_bounded(0, alt - 1, en, ust + 1).lower()
            if kelime and re.search(kelime, satir):
                return yer
            ilk = ilk or yer
    return ilk


def yerleri_bul(icerik: bytes, ham: HamBelge) -> dict[str, dict[str, Any]]:
    """Alan adı → yer. Bulunamayan alan sözlükte yer almaz."""
    yerler: dict[str, Yer] = {}
    with KILIT:
        belge = pdfium.PdfDocument(icerik)
        try:
            for alan, kelime in SATIR_KELIMESI.items():
                if (deger := getattr(ham, alan)) and (yer := _bul(belge, deger.strip(), kelime)):
                    yerler[alan] = yer
            kutular = [y for k in ham.kalemler for d in (k.aciklama, k.tutar) if d and (y := _bul(belge, d))]
            if kutular:
                x, y = min(k.x for k in kutular), min(k.y for k in kutular)
                yerler["kalemler"] = Yer(sayfa=kutular[0].sayfa, x=x, y=y, en=max(k.x + k.en for k in kutular) - x,
                                         boy=max(k.y + k.boy for k in kutular) - y, oran=kutular[0].oran)
        finally:
            belge.close()
    return {a: y.model_dump() for a, y in yerler.items()}


def sayfa_resmi(icerik: bytes, sayfa: int = 0) -> bytes:
    with KILIT:
        belge = pdfium.PdfDocument(icerik)
        try:
            if not 0 <= sayfa < len(belge):
                raise KayitYok(sayfa)
            resim = belge[sayfa].render(scale=2.2).to_pil()
        finally:
            belge.close()
    cikti = io.BytesIO()
    resim.convert("L").save(cikti, "PNG")
    return cikti.getvalue()


def sayfa_sayisi(icerik: bytes) -> int:
    with KILIT:
        belge = pdfium.PdfDocument(icerik)
        try:
            return len(belge)
        finally:
            belge.close()
