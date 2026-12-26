"""Belge içi ve belgeler arası tutarlılık kontrolleri.

Buradaki kurallar modelden bağımsızdır. Bir alanın "doğru okunmuş" görünmesi
yetmez; matematiği tutmayan belge insana gider.
"""

from __future__ import annotations

from decimal import Decimal

from .modeller import Belge, goster

KURUS = Decimal("0.02")
TUR = {"fatura": "fatura", "irsaliye": "irsaliye", "gumruk": "gümrük", "bilinmiyor": "bilinmeyen belge"}
ZORUNLU = {
    "fatura": ["belge_no", "tarih", "sevkiyat_no", "gonderici_vkn", "ara_toplam", "kdv", "genel_toplam"],
    "irsaliye": ["belge_no", "tarih", "sevkiyat_no", "kap_adedi", "brut_kg"],
    "gumruk": ["belge_no", "tarih", "sevkiyat_no", "kap_adedi", "brut_kg"],
}
AD = {"belge_no": "Belge no", "tarih": "Tarih", "sevkiyat_no": "Sevkiyat no", "gonderici_vkn": "Gönderici VKN",
      "ara_toplam": "Ara toplam", "kdv": "KDV", "genel_toplam": "Genel toplam", "kap_adedi": "Kap adedi",
      "brut_kg": "Brüt ağırlık"}


def vkn_gecerli(vkn: str) -> bool:
    """10 haneli vergi kimlik numarasının son hane sağlaması."""
    if len(vkn) != 10 or not vkn.isdigit():
        return False
    toplam = 0
    for i, c in enumerate(vkn[:9]):
        t = (int(c) + 9 - i) % 10
        toplam += 9 if t == 9 else t * 2 ** (9 - i) % 9
    return (10 - toplam % 10) % 10 == int(vkn[9])


def belge_kontrol(b: Belge, sevkiyat: bool = True) -> list[str]:
    """sevkiyat=False: muhasebeye gelen gider faturasında sevkiyat numarası aranmaz."""
    if b.tur == "bilinmiyor":
        return ["Belge türü anlaşılamadı"]
    sorunlar = [f"{AD[a]} okunamadı" for a in ZORUNLU[b.tur]
                if getattr(b, a) is None and (sevkiyat or a != "sevkiyat_no")]
    if not b.kalemler:
        sorunlar.append("Kalem satırı bulunamadı")
    if b.gonderici_vkn and not vkn_gecerli(b.gonderici_vkn):
        sorunlar.append(f"VKN sağlaması tutmuyor: {b.gonderici_vkn}")

    if b.tur == "fatura":
        for k in b.kalemler:
            if None in (k.miktar, k.birim_fiyat, k.tutar):
                sorunlar.append(f"Kalemde eksik sayı: {k.aciklama}")
            elif abs(k.miktar * k.birim_fiyat - k.tutar) > KURUS:
                sorunlar.append(f"Kalem tutarı yanlış: {k.aciklama}")
        tutarlar = [k.tutar for k in b.kalemler if k.tutar is not None]
        if tutarlar and b.ara_toplam is not None and abs(sum(tutarlar) - b.ara_toplam) > KURUS:
            sorunlar.append(f"Kalemlerin toplamı {sum(tutarlar)}, ara toplam {b.ara_toplam}")
        if None not in (b.ara_toplam, b.kdv, b.genel_toplam) and abs(b.ara_toplam + b.kdv - b.genel_toplam) > KURUS:
            sorunlar.append(f"Ara toplam + KDV {b.ara_toplam + b.kdv}, genel toplam {b.genel_toplam}")
    return sorunlar


def _yaz(degerler: dict[str, Decimal]) -> str:
    return ", ".join(f"{TUR[t]} {goster(d)}" for t, d in sorted(degerler.items()))


def sevkiyat_kontrol(belgeler: list[Belge]) -> list[str]:
    """Aynı sevkiyatın fatura, irsaliye ve gümrük belgesini karşılaştırır."""
    sorunlar = []
    turler = [b.tur for b in belgeler]
    for tur, ad in (("fatura", "Fatura"), ("irsaliye", "İrsaliye"), ("gumruk", "Gümrük beyannamesi")):
        if tur not in turler:
            sorunlar.append(f"{ad} eksik")
        elif turler.count(tur) > 1:
            sorunlar.append(f"{ad} birden fazla")
    for alan, ad in (("kap_adedi", "Kap adedi"), ("brut_kg", "Brüt ağırlık")):
        degerler = {b.tur: getattr(b, alan) for b in belgeler if getattr(b, alan) is not None}
        if len(set(degerler.values())) > 1:
            sorunlar.append(f"{ad} uyuşmuyor: " + _yaz(degerler))
    miktarlar = {b.tur: sum((k.miktar or Decimal(0) for k in b.kalemler), Decimal(0)) for b in belgeler if b.kalemler}
    if len(set(miktarlar.values())) > 1:
        sorunlar.append("Toplam miktar uyuşmuyor: " + _yaz(miktarlar))
    return sorunlar
