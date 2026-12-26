from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from lojistik_evrak import Belge, ClaudeCikarici, Depo, HamBelge, KuralCikarici
from lojistik_evrak.cikarim import CikarimHatasi, pdf_metni, tekrar_denemeli
from lojistik_evrak.dogrulama import belge_kontrol, sevkiyat_kontrol, vkn_gecerli
from lojistik_evrak.modeller import CEVIRICI, Kalem, goster, sayi, tarih

ORNEK = Path(__file__).parent.parent / "ornekler"


def pdf(ad):
    return (ORNEK / ad).read_bytes()


@pytest.fixture
def depo():
    d = Depo()
    for yol in sorted(ORNEK.glob("*.pdf")):
        d.isle(yol.name, yol.read_bytes(), KuralCikarici())
    return d


@pytest.mark.parametrize(("metin", "beklenen"), [
    ("1.240,50", "1240.50"), ("1.240", "1240"), ("12.5", "12.5"), ("107.683,58 EUR", "107683.58"), ("", None),
    ("yok", None),
])
def test_turkce_sayi(metin, beklenen):
    assert sayi(metin) == (Decimal(beklenen) if beklenen else None)


@pytest.mark.parametrize("metin", ["01.12.2026", "1 Aralık 2026", "2026-12-01"])
def test_tarih_bicimleri(metin):
    assert tarih(metin) == date(2026, 12, 1)


def test_olmayan_tarih_none_olur():
    assert tarih("31.02.2026") is None


@pytest.mark.parametrize("deger", [Decimal("12.345"), Decimal("1240.50"), Decimal("7")])
def test_formda_gosterilen_sayi_aynen_geri_gelir(deger):
    assert CEVIRICI["brut_kg"](goster(deger)) == deger


def fatura(**degisen):
    kalem = Kalem(aciklama="Kumaş", miktar=Decimal(10), birim_fiyat=Decimal("5"), tutar=Decimal("50"))
    alanlar = {"tur": "fatura", "belge_no": "F1", "tarih": date(2026, 12, 1), "sevkiyat_no": "SVK-1",
               "gonderici_vkn": "1234567890", "ara_toplam": Decimal(50), "kdv": Decimal(10),
               "genel_toplam": Decimal(60), "kalemler": [kalem]}
    return Belge(**alanlar | degisen)


def test_dogru_fatura_gecer():
    assert vkn_gecerli("1234567890")
    assert belge_kontrol(fatura()) == []


@pytest.mark.parametrize(("degisen", "beklenen"), [
    ({"genel_toplam": Decimal(70)}, "genel toplam"),
    ({"ara_toplam": Decimal(40), "genel_toplam": Decimal(50)}, "ara toplam"),
    ({"gonderici_vkn": "1234567891"}, "VKN"),
    ({"tarih": None}, "Tarih okunamadı"),
])
def test_hatali_fatura_yakalanir(degisen, beklenen):
    assert any(beklenen in str(s) for s in belge_kontrol(fatura(**degisen)))


def test_sevkiyat_eksik_ve_uyusmayan_belgeyi_soyler():
    irsaliye = Belge(tur="irsaliye", brut_kg=Decimal(100), kap_adedi=Decimal(3))
    gumruk = Belge(tur="gumruk", brut_kg=Decimal(150), kap_adedi=Decimal(3))
    sorunlar = [str(s) for s in sevkiyat_kontrol([irsaliye, gumruk])]
    assert "Fatura eksik" in sorunlar
    assert any("Brüt ağırlık uyuşmuyor" in s for s in sorunlar)


def test_taninmayan_sablon_insana_gider(depo):
    b = [x for x in depo.listele() if x["dosya"].startswith("SVK-5004")]
    assert len(b) == 3 and all(x["durum"] == "inceleme" for x in b)


def test_ayni_dosya_iki_kez_eklenmez(depo):
    once = len(depo.listele())
    assert depo.isle("kopya.pdf", pdf("SVK-5001_fatura.pdf"), KuralCikarici())[1] is False
    assert len(depo.listele()) == once


def test_duzeltme_sorunu_gidermeden_onaylanmaz(depo):
    kimlik = next(b["id"] for b in depo.listele() if b["dosya"] == "SVK-5001_fatura.pdf")
    assert depo.onayla(kimlik, {"gonderici_vkn": "111"})
    assert depo.getir(kimlik)["durum"] == "inceleme"
    assert depo.onayla(kimlik, {"gonderici_vkn": "1234567890"}) == []
    assert depo.getir(kimlik)["durum"] == "onaylandi"
    assert [g["olay"] for g in depo.gecmis(kimlik)] == ["okundu", "düzeltildi", "onaylandı"]


@pytest.mark.parametrize("icerik", [b"pdf degil", b""])
def test_bozuk_pdf_anlasilir_hata_verir(icerik):
    with pytest.raises(CikarimHatasi, match="okunamadı"):
        pdf_metni(icerik)


class SahteClaude:
    def __init__(self, *cevaplar, stop="end_turn"):
        self.cevaplar, self.stop, self.istekler, self.messages = list(cevaplar), stop, [], self

    def parse(self, **istek):
        self.istekler.append(istek)
        return SimpleNamespace(stop_reason=self.stop, parsed_output=self.cevaplar.pop(0))


def test_claude_sorunu_gorunce_bir_kez_daha_okur():
    sahte = SahteClaude(HamBelge(tur="fatura"), HamBelge(tur="fatura", belge_no="F1"))
    ham, sorunlar, deneme = tekrar_denemeli(
        ClaudeCikarici(sahte), "metin", lambda h: [] if h.belge_no else ["Belge no okunamadı"])
    assert (ham.belge_no, sorunlar, deneme) == ("F1", [], 2)
    assert "Belge no okunamadı" in sahte.istekler[1]["messages"][0]["content"][-1]["text"]


def test_yarim_kalan_model_ciktisi_kabul_edilmez():
    with pytest.raises(CikarimHatasi, match="max_tokens"):
        ClaudeCikarici(SahteClaude(None, stop="max_tokens")).cikar("metin")


def test_insansiz_gecen_belgede_yanlis_alan_yok():
    from degerlendir import olc

    s = olc(adet=20, tohum=5)
    assert s["gecen"] > 0 and s["gecende_yanlis"] == 0
    assert s["yakalanan"] == s["hatali"] > 0


def test_kisisel_bilgi_claudea_gitmeden_gizlenir():
    sahte = SahteClaude(HamBelge(tur="fatura", gonderici_vkn="[TCKN_1]", gonderici="Ayşe Örnek"))
    ham = ClaudeCikarici(sahte).cikar(
        "Gönderici VKN: 10000000146 Tel 0532 000 00 00 a@ornek.com TR330006100519786457841326 Tutar 1.240,50",
        ["10000000146 geçersiz"])
    giden = str(sahte.istekler[-1]["messages"])
    assert not any(x in giden for x in ("10000000146", "0532", "a@ornek.com", "TR33")) and "1.240,50" in giden
    assert ham.gonderici_vkn == "10000000146"
