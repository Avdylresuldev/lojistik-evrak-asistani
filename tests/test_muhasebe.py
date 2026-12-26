import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from degerlendir_muhasebe import banka_olc, hesap_olc
from lojistik_evrak import Depo, KuralCikarici
from lojistik_evrak.muhasebe import (
    AcikFatura,
    ClaudeHesapci,
    HesapKarari,
    KuralHesapci,
    Muhasebe,
    MuhasebeHatasi,
    eslestir,
    ornek_yukle,
)
from lojistik_evrak.web import uygulama

VKN, GUN = "1234567890", date(2026, 12, 1)


@pytest.fixture
def m():
    m = Muhasebe(Depo().db)
    m.cari_ekle(VKN, "Örnek Dokuma A.Ş.", 30)
    return m


@pytest.fixture
def ornek():
    m = Muhasebe(Depo().db)
    ornek_yukle(m, KuralCikarici(), Path(__file__).parent.parent / "ornekler" / "muhasebe")
    return m


def al(m, yon="gelen", no="FTR2026000000001", aciklama="Motorin", matrah=100_00, kdv=20_00, vkn=VKN):
    return m.fatura_al(yon, no, vkn, "Yeni Firma", GUN, aciklama, matrah, kdv, matrah + kdv)


def satirlar(m, fis):
    return [(r["hesap"], r["borc"], r["alacak"]) for r in m.db.execute("SELECT * FROM yevmiye WHERE fis = ?", (fis,))]


def test_gelen_fatura_kaydi(m):
    assert satirlar(m, m.kaydet(al(m), "740", "Avdy")) == [("740", 100_00, 0), ("191", 20_00, 0), ("320", 0, 120_00)]


def test_giden_fatura_kaydi(m):
    fis = m.kaydet(al(m, "giden"), "600", "Avdy")
    assert satirlar(m, fis) == [("120", 120_00, 0), ("600", 0, 100_00), ("391", 0, 20_00)]


def test_dengesiz_fis_yazilmaz(m):
    with pytest.raises(MuhasebeHatasi, match="dengede değil"):
        m._fis_yaz("2026-12-01", [("740", 100, 0), ("320", 0, 99)], "x", None, "Avdy")
    assert m.mizan() == []


def test_yevmiye_silinemez_ve_degistirilemez(m):
    m.kaydet(al(m), "740", "Avdy")
    for sql in ("DELETE FROM yevmiye", "UPDATE yevmiye SET borc = 1 WHERE borc > 0"):
        with pytest.raises(sqlite3.IntegrityError, match="ters kayıt"):
            m.db.execute(sql)


def test_iptal_ters_kayit_yazar(m):
    f = al(m)
    m.kaydet(f, "740", "Avdy")
    m.iptal(f, "yanlış hesap", "Avdy", GUN)
    assert all(r["borc"] == r["alacak"] for r in m.mizan())
    assert len(m.fisler()) == 2 and m.fatura(f)["durum"] == "iptal"
    al(m)  # iptal edilen fatura doğru hesapla yeniden girilebilir
    assert m.bekleyen("fatura")[0]["sorunlar"] == []


@pytest.mark.parametrize(("degisen", "sorun"), [
    ({"kdv": 18_00}, "KDV oranı alışılmadık: %18"), ({"vkn": "9999999999"}, "Cari kart yok"),
])
def test_sorunlu_fatura_kaydedilmez(m, degisen, sorun):
    f = al(m, **degisen)
    assert any(sorun in x for x in m.bekleyen("fatura")[0]["sorunlar"])
    with pytest.raises(MuhasebeHatasi, match="Önce sorun giderilmeli"):
        m.kaydet(f, "740", "Avdy")


def test_ayni_fatura_iki_kez_girilmez(m):
    m.kaydet(al(m), "740", "Avdy")
    al(m)
    assert m.bekleyen("fatura")[0]["sorunlar"] == ["Bu fatura daha önce girilmiş"]


def test_cari_acilinca_fatura_acilir(m):
    f = al(m, vkn="9999999999")
    m.cari_ekle("9999999999", "Yeni Firma", 15)
    assert m.fatura(f)["vade"] == "2026-12-16"
    m.kaydet(f, "740", "Avdy")


def test_kisi_adi_olmadan_kayit_yok(m):
    f = al(m)
    with pytest.raises(MuhasebeHatasi, match="kişi"):
        m.kaydet(f, "740", "  ")
    assert m.fatura(f)["durum"] == "bekliyor"


def test_firma_gecmisi_onerir_celiskide_insana_birakir(m):
    m.kaydet(al(m), "740", "Avdy")
    al(m, no="FTR2026000000002", aciklama="AdBlue sıvısı")
    al(m, no="FTR2026000000003", aciklama="Fuar katılımı")
    a, b = m.bekleyen("fatura")
    assert (a["hesap"], a["guven"]) == ("740", 0.9)
    assert (b["hesap"], b["guven"]) == ("760", 0.4)


ACIK = [AcikFatura(1, "ORN2026000000001", "Çınar Tekstil A.Ş.", 500_00),
        AcikFatura(2, "ORN2026000000002", "Çınar Gıda Ltd. Şti.", 700_00),
        AcikFatura(3, "ORN2026000000003", "Çınar Gıda Ltd. Şti.", 300_00)]


@pytest.mark.parametrize(("aciklama", "tutar", "faturalar", "kesin"), [
    ("EFT ORN 2026000000001 ODEME", 500_00, [1], True),
    ("EFT ORN2026000000001 KISMI", 200_00, [1], False),
    ("HAVALE CINAR GIDA LTD", 700_00, [2], True),
    ("HAVALE CINAR GIDA LTD", 1000_00, [2, 3], False),
    ("HAVALE CINAR GIDA AVANS", 700_00, [2], False),
    ("HAVALE CINAR MOBILYA", 500_00, [1], False),  # ad yarım uyuyor: kesin değil
    ("HAVALE", 300_00, [3], False),
    ("HAVALE YABANCI", 1_00, [], False),
])
def test_banka_eslestirme(aciklama, tutar, faturalar, kesin):
    e = eslestir(aciklama, tutar, ACIK)
    assert (e.faturalar, e.kesin) == (faturalar, kesin)


def test_kismi_odeme_kalani_birakir(m):
    f = al(m, "giden")
    m.kaydet(f, "600", "Avdy")
    m.banka_al("tarih;aciklama;tutar\n05.12.2026;EFT FTR2026000000001;50,00\n")
    m.banka_eslestir()
    m.banka_onayla(1, [f], "Avdy")
    assert m.acik_faturalar("giden")[0].kalan == 70_00
    with pytest.raises(MuhasebeHatasi):
        m.banka_onayla(1, [f], "Avdy")  # aynı hareket ikinci kez kullanılamaz


def test_ayni_ekstre_iki_kez_girmez(m):
    metin = "tarih;aciklama;tutar\n05.12.2026;EFT;50,00\n"
    assert (m.banka_al(metin), m.banka_al(metin)) == ((1, 0), (0, 1))
    with pytest.raises(MuhasebeHatasi, match="okunamadı"):
        m.banka_al("tarih;aciklama;tutar\n05.12.2026;EFT;elli\n")


def test_kdv_ozeti(m):
    m.kaydet(al(m), "740", "Avdy")
    assert m.kdv_ozeti("2026-12") == {"hesaplanan": 0, "indirilecek": 20_00, "odenecek": 0, "devreden": 20_00}
    m.kaydet(al(m, "giden", matrah=500_00, kdv=100_00), "600", "Avdy")
    assert m.kdv_ozeti("2026-12")["odenecek"] == 80_00
    assert m.kdv_ozeti("2026-11")["odenecek"] == 0


def test_ornek_veri(ornek):
    sorunlar = {f["no"]: f["sorunlar"] for f in ornek.bekleyen("fatura") if f["sorunlar"]}
    assert len(sorunlar) == 4 and len(ornek.bekleyen("fatura")) == 10
    assert sorunlar["HYL2026000000652"] == ["Fatura başka firmaya kesilmiş: Hayali Mobilya A.Ş."]
    mizan = ornek.mizan()
    assert sum(r["borc"] for r in mizan) == sum(r["alacak"] for r in mizan) > 0
    assert [v["no"] for v in ornek.vade_raporu(date(2026, 12, 28))][0] == "ORN2026000000201"


def test_olcum_emin_denen_is_yanlis_olmamali():
    assert hesap_olc("hesap_1.csv")["emin_yanlis"] == hesap_olc("hesap_2.csv")["emin_yanlis"] == []
    assert banka_olc(100, range(20, 23))["otomatik_yanlis"] == []


@pytest.mark.parametrize("emin", [True, False])
def test_claude_hesap_onerisi(emin):
    karar = HesapKarari(hesap="740", emin=emin, neden="Araç gideri")
    istemci = SimpleNamespace(messages=SimpleNamespace(
        parse=lambda **k: SimpleNamespace(parsed_output=karar, stop_reason="end_turn")))
    assert ClaudeHesapci(istemci).oner("Dorse balatası").guven == (0.9 if emin else 0.4)


def test_kural_bilmedigini_soyler():
    assert KuralHesapci().oner("Danışmanlık").hesap is None


def test_web(ornek):
    c = uygulama(Depo(), KuralCikarici(), muhasebe_defteri=ornek, bugun=date(2026, 12, 28)).test_client()
    sayfa = c.get("/muhasebe").text
    assert "Bu fatura daha önce girilmiş" in sayfa and "KDV oranı alışılmadık" in sayfa
    f = next(x for x in ornek.bekleyen("fatura") if not x["sorunlar"])
    r = c.post(f"/muhasebe/fatura/{f['id']}/kaydet", data={"kullanici": "Avdy", f"hesap_{f['id']}": "740"})
    assert r.status_code == 302 and ornek.fatura(f["id"])["durum"] == "kayitli"
    r = c.post(f"/muhasebe/fatura/{f['id']}/kaydet", data={"kullanici": "Avdy", f"hesap_{f['id']}": "740"})
    assert r.status_code == 422 and "Hiçbir kayıt değişmedi" in r.text
    assert c.post(f"/muhasebe/fatura/{f['id']}/iptal", data={"kullanici": "Avdy", "neden": "deneme"}).status_code == 302
    assert "Ters kayıt" in c.get("/muhasebe/defter").text
    assert c.post(f"/muhasebe/fatura/{f['id']}/kaydet", headers={"Origin": "http://kotu.example"}).status_code == 403
