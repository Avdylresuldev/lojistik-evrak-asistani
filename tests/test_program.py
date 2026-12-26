"""Programın bütünü: kurulum, giriş, belge bırakma, yapılacak işler."""

import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from lojistik_evrak import Belge, ClaudeCikarici, HamBelge, KuralCikarici
from lojistik_evrak.dogrulama import Sorun, vkn_gecerli, vkn_son_hane
from lojistik_evrak.ekstre import EkstreHatasi, ekstre_oku
from lojistik_evrak.modeller import Kalem
from lojistik_evrak.rehber import belge_isi, fatura_isi, isler, sevkiyat_isi
from lojistik_evrak.web import uygulama
from lojistik_evrak.yer import sayfa_resmi, yerleri_bul
from ornek_uret import ciz, font_yukle

ORNEK = Path(__file__).parent.parent / "ornekler"
GUN = date(2026, 12, 28)
KOD, PAROLA = "deneme-kodu", "uzun-bir-parola"


@pytest.fixture
def kurulu(tmp_path):
    """Gerçek kurulum: ilk yönetici hesabı açılmış, içi boş program."""
    app, vt = uygulama(tmp_path, KOD, cikarici=KuralCikarici(), bugun=GUN)
    c = app.test_client()
    c.post("/kurulum", data={"kod": KOD, "kurum": "Örnek Lojistik A.Ş.", "ad": "Avdy", "parola": PAROLA,
                             "parola2": PAROLA})
    return app, vt, c


@pytest.fixture
def demo(tmp_path):
    return uygulama(tmp_path, demo=True, cikarici=KuralCikarici())[0].test_client()


def birak(c, *dosyalar):
    return c.post("/yukle", data={"dosya": [(io.BytesIO(d), ad) for ad, d in dosyalar]}, follow_redirects=True).text


def ornek(ad):
    return ad, (ORNEK / ad).read_bytes()


# --- Kurulum ve giriş ---

def test_kurulmadan_hicbir_sayfa_acilmaz(tmp_path):
    c = uygulama(tmp_path, KOD, cikarici=KuralCikarici())[0].test_client()
    for yol in ("/", "/muhasebe", "/yedek.db", "/api/sevkiyatlar", "/belge/1/sayfa-0.png"):
        assert c.get(yol).headers["Location"] == "/kurulum"
    assert c.get("/saglik").json == {"calisiyor": True}
    veri = {"kurum": "X", "ad": "a", "parola": PAROLA, "parola2": PAROLA}
    assert "kodu yanlış" in c.post("/kurulum", data={**veri, "kod": "tahmin"}).text
    assert "en az 10" in c.post("/kurulum", data={**veri, "kod": KOD, "parola": "kısa", "parola2": "kısa"}).text
    assert c.post("/kurulum", data={**veri, "kod": KOD}).headers["Location"] == "/"
    assert c.get("/kurulum?kod=" + KOD).headers["Location"] == "/giris"  # ikinci kez kurulamaz


def test_giris_ve_yetki(kurulu):
    app, _, yonetici = kurulu
    yonetici.post("/yonetim/kullanici", data={"ad": "Deniz", "parola": PAROLA, "rol": "calisan"})
    c = app.test_client()
    assert c.get("/").headers["Location"] == "/giris"
    assert "yanlış" in c.post("/giris", data={"ad": "Deniz", "parola": "yanlis-parola"}).text
    c.post("/giris", data={"ad": "deniz", "parola": PAROLA})
    assert c.get("/").status_code == 200
    assert c.get("/yonetim").status_code == c.get("/yedek.db").status_code == 403


def test_cok_yanlis_deneme_bekletir(kurulu):
    c = kurulu[0].test_client()
    for _ in range(5):
        c.post("/giris", data={"ad": "Avdy", "parola": "yanlis-parola"})
    assert "Çok fazla" in c.post("/giris", data={"ad": "Avdy", "parola": PAROLA}).text


def test_parola_degisince_eski_oturum_duser(kurulu):
    app, _, c = kurulu
    baska = app.test_client()
    baska.post("/giris", data={"ad": "Avdy", "parola": PAROLA})
    c.post("/parola", data={"eski": PAROLA, "yeni": PAROLA + "2"})
    assert c.get("/").status_code == 200
    assert baska.get("/").headers["Location"] == "/giris"


def test_baska_sitenin_formu_reddedilir(kurulu):
    assert kurulu[2].post("/yukle", headers={"Origin": "https://baska-site.example"}).status_code == 403


def test_yedekte_api_anahtari_yok(kurulu):
    _, vt, c = kurulu
    c.post("/yonetim", data={"anahtar": "sk-ant-deneme-1234"})
    assert vt.ayar("claude_anahtari") and b"sk-ant-deneme" not in c.get("/yedek.db").data


# --- Belge bırakma ---

def test_ilk_acilis_yol_gosterir(kurulu):
    assert "İlk belgelerini bırak" in kurulu[2].get("/").text


def test_belge_birakinca_is_cikar(kurulu):
    c = kurulu[2]
    sayfa = birak(c, *(ornek(f"SVK-5002_{t}.pdf") for t in ("fatura", "irsaliye", "gumruk")))
    assert "Ağırlık belgelerde 50 kg farklı" in sayfa and "kantar fişine" in sayfa
    assert 'class="kalem"' in sayfa  # hata belgenin üstünde işaretli
    assert "zaten yüklenmişti" in birak(c, ornek("SVK-5002_fatura.pdf"))
    assert c.get("/belge/1/sayfa-0.png").data.startswith(b"\x89PNG")
    assert c.get("/belge/99").status_code == c.get("/belge/1/sayfa-7.png").status_code == 404


def test_duzeltilmis_belge_eskisinin_yerine_gecer(kurulu, tmp_path):
    c = kurulu[2]
    birak(c, *(ornek(f"SVK-5002_{t}.pdf") for t in ("fatura", "irsaliye", "gumruk")))
    gumruk = next(b for b in c.get("/api/sevkiyatlar").json[0]["belgeler"] if b["tur"] == "gumruk")
    irsaliye = next(b for b in c.get("/api/sevkiyatlar").json[0]["belgeler"] if b["tur"] == "irsaliye")
    font_yukle()
    ciz(tmp_path / "yeni.pdf", "gumruk", "A", {**gumruk, "brut_kg": irsaliye["brut_kg"]})
    birak(c, ("yeni.pdf", (tmp_path / "yeni.pdf").read_bytes()))
    s = c.get("/api/sevkiyatlar").json[0]
    assert s["sorunlar"] == [] and len(s["belgeler"]) == 3
    assert "Yapılacak iş yok" in c.get("/").text
    assert "Düzeltilmiş sürümü yüklendi" in c.get(f"/belge/{gumruk['id']}").text


def test_gider_faturasi_muhasebeye_gider(kurulu):
    c = kurulu[2]
    assert "1 gider faturası muhasebeye gitti" in birak(c, ("g.pdf", (ORNEK / "muhasebe/gider_01.pdf").read_bytes()))
    assert "Numune Akaryakıt" in c.get("/muhasebe").text and c.get("/api/sevkiyatlar").json == []


def test_okunamayan_dosya_digerlerini_engellemez(kurulu):
    sayfa = birak(kurulu[2], ("bozuk.pdf", b"bozuk"), ornek("SVK-5005_fatura.pdf"))
    assert "bozuk.pdf: PDF okunamadı" in sayfa and "1 belge sorunsuz" in sayfa


def test_farki_kabul_etmek_neden_ister_ve_fark_degisince_duser(kurulu):
    _, vt, c = kurulu
    birak(c, *(ornek(f"SVK-5002_{t}.pdf") for t in ("fatura", "irsaliye", "gumruk")))
    assert "Neden kabul" in c.post("/sevkiyat/SVK-5002/kabul", data={"neden": " "}, follow_redirects=True).text
    c.post("/sevkiyat/SVK-5002/kabul", data={"neden": "Palet ağırlığı"})
    assert "Yapılacak iş yok" in c.get("/").text
    kimlik = next(b["id"] for b in c.get("/api/sevkiyatlar").json[0]["belgeler"] if b["tur"] == "irsaliye")
    c.post(f"/belge/{kimlik}", data={"brut_kg": "100"})
    assert "Ağırlık belgelerde" in c.get("/").text


def test_taninmayan_belge_elle_doldurulur(kurulu):
    c = kurulu[2]
    assert "Bir belge okunamadı" in birak(c, ornek("SVK-5004_irsaliye.pdf"))
    assert "Belge onaylandı" in c.post("/belge/1", follow_redirects=True, data={
        "tur": "irsaliye", "belge_no": "IRS1", "tarih": "14.12.2026", "sevkiyat_no": "SVK-5004", "kap_adedi": "4",
        "brut_kg": "1.200,50", "kalemler": "Kumaş; 10"}).text


# --- Bütün sayfalar ve muhasebe ---

def test_demo_sayfalari(demo):
    for yol in ("/", "/sevkiyatlar", "/sevkiyat/SVK-5001", "/belge/1", "/muhasebe", "/muhasebe/fisler", "/yonetim"):
        assert demo.get(yol).status_code == 200, yol
    ana = demo.get("/").text
    assert "yalnızca irsaliye eksik" in ana and "A.Ş.. " not in ana
    for baslik in ("vergi numarası yanlış", "hesap tutmuyor", "İrsaliye henüz gelmedi", "3 belge okunamadı",
                   "ikinci kez gelmiş", "KDV oranı yanlış", "bize kesilmemiş", "70 gündür ödeme yapılmadı"):
        assert baslik in ana, baslik
    assert len(re.findall("Mesajı kopyala", ana)) >= 6


def test_muhasebe_akisi(demo):
    sayfa = demo.get("/muhasebe").text
    kimlik = re.search(r"/muhasebe/fatura/(\d+)/kaydet", sayfa)[1]
    assert "Kaydedildi, fiş" in demo.post(f"/muhasebe/fatura/{kimlik}/kaydet", data={"hesap": "740"},
                                          follow_redirects=True).text
    tekrar = demo.post(f"/muhasebe/fatura/{kimlik}/kaydet", data={"hesap": "740"}, follow_redirects=True).text
    assert "Hiçbir kayıt değişmedi" in tekrar
    demo.post(f"/muhasebe/fatura/{kimlik}/iptal", data={"neden": "deneme"})
    assert "Ters kayıt" in demo.get("/muhasebe/fisler").text
    satirlar = list(load_workbook(io.BytesIO(demo.get("/muhasebe/fisler.xlsx").data)).active.values)
    assert sum(s[4] for s in satirlar[1:]) == pytest.approx(sum(s[5] for s in satirlar[1:]))


# --- Rehber: her hatanın bir cevabı olmalı ---

FATURA = Belge(tur="fatura", belge_no="F1", sevkiyat_no="S1", gonderici="Deneme A.Ş.", gonderici_vkn="1234567891",
               kalemler=[Kalem(aciklama="Kumaş", miktar=Decimal(1))])
B = {"id": 1, "belge": FATURA, "dosya": "f.pdf", "yerler": {}, "sorunlar": [], "durum": "inceleme"}
SEV = {"no": "S1", "belgeler": [B, {**B, "id": 2, "belge": FATURA.model_copy(update={"tur": "irsaliye"})}]}
F = {"id": 3, "no": "F1", "cari": "Deneme A.Ş.", "yerler": {}}


@pytest.mark.parametrize("i", [
    *(belge_isi(B, Sorun(kod=k, mesaj="M", alanlar=("gonderici_vkn",)), "Biz") for k in ("vkn", "toplam")),
    *(sevkiyat_isi(SEV, Sorun(kod=k, mesaj="M", alanlar=(a,)), "Biz") for k, a in (
        ("uyusmuyor", "miktar"), ("eksik", "gumruk"), ("eksik", "irsaliye"), ("fazla", "fatura"))),
    *(fatura_isi(F, Sorun(kod=k, mesaj="M"), "Biz") for k in (
        "mukerrer", "cari_yok", "baska_firma", "kdv_orani", "vkn", "toplam", "doviz", "okunamadi", "tur")),
], ids=lambda i: i.baslik)
def test_her_hata_ne_yapilacagini_soyler(i):
    assert i.baslik and i.yap and i.neden and i.adimlar and i.git and i.buton
    if i.mesaj:
        assert i.mesaj.metin.startswith("Merhaba") and i.mesaj.metin.endswith("Biz")


def test_vkn_dogru_son_haneyi_soyler():
    assert vkn_son_hane("1234567891") == 0 and vkn_gecerli("1234567890")
    assert "0 olmalıydı, 1 yazıyor" in belge_isi(B, Sorun(kod="vkn", mesaj="", alanlar=("gonderici_vkn",)), "").neden


def test_en_onemli_is_ustte(tmp_path):
    from lojistik_evrak.depo import Depo
    from lojistik_evrak.muhasebe import Muhasebe
    from lojistik_evrak.web import tl

    vt = uygulama(tmp_path, demo=True, cikarici=KuralCikarici())[1]
    liste = isler(Depo(vt), Muhasebe(vt), "Biz", GUN, False, tl)
    assert [i.oncelik for i in liste] == sorted(i.oncelik for i in liste)
    assert liste[0].konu == "SVK-5002"


# --- Belgedeki yer, taranmış belge, banka dosyaları ---

def test_isaret_dogru_satira_duser():
    icerik = (ORNEK / "SVK-5003_fatura.pdf").read_bytes()
    from lojistik_evrak.cikarim import pdf_metni

    y = yerleri_bul(icerik, KuralCikarici().cikar(pdf_metni(icerik)))
    assert y["belge_no"]["y"] < y["gonderici_vkn"]["y"] < y["kalemler"]["y"] < y["ara_toplam"]["y"]
    assert y["ara_toplam"]["y"] < y["kdv"]["y"] < y["genel_toplam"]["y"]  # aynı sayı üç yerde geçse de
    with pytest.raises(KeyError):
        sayfa_resmi(icerik, 5)


def test_taranmis_belge_claude_varsa_pdf_olarak_gider():
    from types import SimpleNamespace as N

    from reportlab.pdfgen import canvas

    from lojistik_evrak.cikarim import MetinYok
    from lojistik_evrak.depo import oku

    dosya = io.BytesIO()
    c = canvas.Canvas(dosya)
    c.rect(100, 100, 50, 50)
    c.save()
    with pytest.raises(MetinYok, match="Claude anahtarı"):
        oku(dosya.getvalue(), KuralCikarici())
    istekler = []
    sahte = N(messages=N(parse=lambda **i: istekler.append(i) or N(
        stop_reason="end_turn", parsed_output=HamBelge(tur="irsaliye", belge_no="I1"))))
    assert oku(dosya.getvalue(), ClaudeCikarici(sahte)).belge.belge_no == "I1"
    assert istekler[0]["messages"][0]["content"][0]["type"] == "document"


def excel(*satirlar):
    k, c = Workbook(), io.BytesIO()
    for s in satirlar:
        k.active.append(s)
    k.save(c)
    return c.getvalue()


@pytest.mark.parametrize(("ad", "icerik"), [
    ("a.csv", "Tarih;Açıklama;Tutar\n05.12.2026;EFT;1.250,50\n06.12.2026;ÜCRET;-3,00\n".encode()),
    ("a.csv", "Tarih;Açıklama;Tutar\n05.12.2026;EFT;1.250,50\n06.12.2026;ÜCRET;-3,00\n".encode("cp1254")),
    ("a.xlsx", excel(["HESAP ÖZETİ"], [], ["İşlem Tarihi", "Açıklama", "Borç", "Alacak", "Bakiye"],
                     ["05.12.2026", "EFT", None, 1250.5, 9], ["06.12.2026", "ÜCRET", 3, None, 6], [], ["Son bakiye"])),
])
def test_farkli_banka_dosyalari(ad, icerik):
    h = ekstre_oku(ad, icerik)
    assert [(x.tarih.day, x.tutar) for x in h] == [(5, Decimal("1250.50")), (6, Decimal(-3))]


@pytest.mark.parametrize("icerik", [b"", b"a;b\n1;2\n", b"tarih;aciklama;tutar\n05.12.2026;EFT;elli\n"])
def test_yanlis_ekstre_anlasilir_hata_verir(icerik):
    with pytest.raises(EkstreHatasi):
        ekstre_oku("a.csv", icerik)
