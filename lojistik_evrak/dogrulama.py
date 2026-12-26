"""Belge içi ve belgeler arası tutarlılık kontrolleri.

Buradaki kurallar modelden bağımsızdır. Bir alanın "doğru okunmuş" görünmesi
yetmez; matematiği tutmayan belge insana gider.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from .modeller import Belge, goster

KURUS, YUZDE = Decimal("0.02"), Decimal("0.01")
TUR = {"fatura": "fatura", "irsaliye": "irsaliye", "gumruk": "gümrük", "bilinmiyor": "bilinmeyen belge"}
ZORUNLU = {
    "fatura": ["belge_no", "tarih", "sevkiyat_no", "gonderici_vkn", "ara_toplam", "kdv", "genel_toplam"],
    "irsaliye": ["belge_no", "tarih", "sevkiyat_no", "kap_adedi", "brut_kg"],
    "gumruk": ["belge_no", "tarih", "sevkiyat_no", "kap_adedi", "brut_kg"],
}
AD = {"belge_no": "Belge no", "tarih": "Tarih", "sevkiyat_no": "Sevkiyat no", "gonderici_vkn": "Gönderici VKN",
      "ara_toplam": "Ara toplam", "kdv": "KDV", "genel_toplam": "Genel toplam", "kap_adedi": "Kap adedi",
      "brut_kg": "Brüt ağırlık", "gonderici": "Gönderici", "alici": "Alıcı"}


class Sorun(BaseModel, frozen=True):
    """Bulunan tek bir hata. `kod` ne yapılacağını seçer (rehber.py), `alanlar` belgede işaretlenecek yeri."""

    kod: str
    mesaj: str
    alanlar: tuple[str, ...] = ()

    def __str__(self) -> str:
        return self.mesaj


def vkn_son_hane(vkn: str) -> int | None:
    """İlk dokuz haneye göre son hanenin ne olması gerektiği. Numara 10 haneli değilse None."""
    if len(vkn) != 10 or not vkn.isdigit():
        return None
    toplam = 0
    for i, c in enumerate(vkn[:9]):
        t = (int(c) + 9 - i) % 10
        toplam += 9 if t == 9 else t * 2 ** (9 - i) % 9
    return (10 - toplam % 10) % 10


def vkn_gecerli(vkn: str) -> bool:
    return (son := vkn_son_hane(vkn)) is not None and son == int(vkn[9])


def belge_kontrol(b: Belge, sevkiyat: bool = True) -> list[Sorun]:
    """sevkiyat=False: muhasebeye gelen gider faturasında sevkiyat numarası aranmaz."""
    if b.tur == "bilinmiyor":
        return [Sorun(kod="tur", mesaj="Belge türü anlaşılamadı")]
    sorunlar = [Sorun(kod="okunamadi", mesaj=f"{AD[a]} okunamadı", alanlar=(a,)) for a in ZORUNLU[b.tur]
                if getattr(b, a) is None and (sevkiyat or a != "sevkiyat_no")]
    if not b.kalemler:
        sorunlar.append(Sorun(kod="okunamadi", mesaj="Kalem satırı bulunamadı", alanlar=("kalemler",)))
    if b.gonderici_vkn and not vkn_gecerli(b.gonderici_vkn):
        sorunlar.append(Sorun(kod="vkn", mesaj=f"VKN sağlaması tutmuyor: {b.gonderici_vkn}",
                              alanlar=("gonderici_vkn",)))

    if b.tur == "fatura":
        for k in b.kalemler:
            if None in (k.miktar, k.birim_fiyat, k.tutar):
                sorunlar.append(Sorun(kod="okunamadi", mesaj=f"Kalemde eksik sayı: {k.aciklama}",
                                      alanlar=("kalemler",)))
            elif abs(k.miktar * k.birim_fiyat - k.tutar) > KURUS:
                sorunlar.append(Sorun(kod="toplam", alanlar=("kalemler",), mesaj=(
                    f"Kalem tutarı yanlış: {k.aciklama} {goster(k.tutar)} yazıyor, "
                    f"{goster((k.miktar * k.birim_fiyat).quantize(YUZDE))} olmalı")))
        tutarlar = [k.tutar for k in b.kalemler if k.tutar is not None]
        if tutarlar and b.ara_toplam is not None and abs(sum(tutarlar) - b.ara_toplam) > KURUS:
            sorunlar.append(Sorun(kod="toplam", alanlar=("ara_toplam",), mesaj=(
                f"Kalemlerin toplamı {goster(sum(tutarlar))}, ara toplam {goster(b.ara_toplam)} yazıyor")))
        if None not in (b.ara_toplam, b.kdv, b.genel_toplam) and abs(b.ara_toplam + b.kdv - b.genel_toplam) > KURUS:
            sorunlar.append(Sorun(kod="toplam", alanlar=("genel_toplam",), mesaj=(
                f"Ara toplam + KDV {goster(b.ara_toplam + b.kdv)}, genel toplam {goster(b.genel_toplam)} yazıyor")))
    return sorunlar


def _yaz(degerler: dict[str, Decimal]) -> str:
    return ", ".join(f"{TUR[t]} {goster(d)}" for t, d in sorted(degerler.items()))


def sevkiyat_kontrol(belgeler: list[Belge]) -> list[Sorun]:
    """Aynı sevkiyatın fatura, irsaliye ve gümrük belgesini karşılaştırır."""
    sorunlar = []
    turler = [b.tur for b in belgeler]
    for tur, ad in (("fatura", "Fatura"), ("irsaliye", "İrsaliye"), ("gumruk", "Gümrük beyannamesi")):
        if tur not in turler:
            sorunlar.append(Sorun(kod="eksik", mesaj=f"{ad} eksik", alanlar=(tur,)))
        elif turler.count(tur) > 1:
            sorunlar.append(Sorun(kod="fazla", mesaj=f"{ad} birden fazla", alanlar=(tur,)))
    for alan, ad in (("kap_adedi", "Kap adedi"), ("brut_kg", "Brüt ağırlık")):
        degerler = {b.tur: getattr(b, alan) for b in belgeler if getattr(b, alan) is not None}
        if len(set(degerler.values())) > 1:
            sorunlar.append(Sorun(kod="uyusmuyor", mesaj=f"{ad} uyuşmuyor: " + _yaz(degerler), alanlar=(alan,)))
    miktarlar = miktar_toplami(belgeler)
    if len(set(miktarlar.values())) > 1:
        sorunlar.append(Sorun(kod="uyusmuyor", mesaj="Toplam miktar uyuşmuyor: " + _yaz(miktarlar),
                              alanlar=("miktar",)))
    return sorunlar


def miktar_toplami(belgeler: list[Belge]) -> dict[str, Decimal]:
    return {b.tur: sum((k.miktar or Decimal(0) for k in b.kalemler), Decimal(0)) for b in belgeler if b.kalemler}
