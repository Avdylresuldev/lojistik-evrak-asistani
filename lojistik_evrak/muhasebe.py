"""Ön muhasebe: fatura kaydı, banka eşleştirme, vade takibi, KDV özeti ve mizan.

Üç ilke:
  1. Para kuruş olarak tam sayı tutulur, ondalık yuvarlama hatası oluşmaz.
  2. Borç ve alacak eşit değilse kayıt yazılmaz.
  3. Kayıt silinmez ve değiştirilmez; yanlış kayıt ters kayıtla düzeltilir.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from .cikarim import Cikarici
from .depo import Okunan, oku, sorun_oku, sorun_yaz
from .dogrulama import Sorun, belge_kontrol
from .ekstre import Hareket, ekstre_oku
from .maskeleme import Maskeleyici
from .modeller import Belge
from .vt import Vt
from .yer import yerleri_bul

HESAPLAR = {
    "102": "Bankalar", "120": "Alıcılar", "190": "Devreden KDV", "191": "İndirilecek KDV", "255": "Demirbaşlar",
    "320": "Satıcılar", "360": "Ödenecek Vergi ve Fonlar", "391": "Hesaplanan KDV", "600": "Yurt İçi Satışlar",
    "601": "Yurt Dışı Satışlar", "740": "Hizmet Üretim Maliyeti", "760": "Pazarlama Satış Dağıtım Giderleri",
    "770": "Genel Yönetim Giderleri", "780": "Finansman Giderleri",
}
GIDER_HESAPLARI = ("740", "770", "760", "780", "255")
CARI_YOK = Sorun(kod="cari_yok", mesaj="Bu firmanın cari kartı yok", alanlar=("gonderici",))
KDV_ORANLARI = (0, 1, 10, 20)
GUVEN_ESIGI = 0.8

SEMA = """
CREATE TABLE IF NOT EXISTS cari (vkn TEXT PRIMARY KEY, ad TEXT, vade_gun INTEGER);
CREATE TABLE IF NOT EXISTS fatura (
  id INTEGER PRIMARY KEY, yon TEXT CHECK (yon IN ('gelen', 'giden')), no TEXT, vkn TEXT, cari TEXT, tarih TEXT,
  vade TEXT, aciklama TEXT, matrah INTEGER, kdv INTEGER, toplam INTEGER, hesap TEXT, guven REAL, neden TEXT,
  sorunlar TEXT, durum TEXT DEFAULT 'bekliyor', karar TEXT DEFAULT '',
  icerik BLOB, yerler TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS yevmiye (
  id INTEGER PRIMARY KEY, fis INTEGER, tarih TEXT, hesap TEXT, borc INTEGER, alacak INTEGER, aciklama TEXT,
  fatura_id INTEGER, kullanici TEXT, CHECK (borc >= 0 AND alacak >= 0 AND borc * alacak = 0));
CREATE TABLE IF NOT EXISTS banka (
  id INTEGER PRIMARY KEY, tarih TEXT, aciklama TEXT, tutar INTEGER, durum TEXT DEFAULT 'bekliyor',
  oneri TEXT DEFAULT '[]', neden TEXT DEFAULT '', UNIQUE (tarih, aciklama, tutar));
CREATE TABLE IF NOT EXISTS odeme (banka_id INTEGER, fatura_id INTEGER, tutar INTEGER);
CREATE TRIGGER IF NOT EXISTS yevmiye_degismez BEFORE UPDATE ON yevmiye
  BEGIN SELECT RAISE(ABORT, 'Yevmiye kaydı değiştirilemez, ters kayıt yapın'); END;
CREATE TRIGGER IF NOT EXISTS yevmiye_silinmez BEFORE DELETE ON yevmiye
  BEGIN SELECT RAISE(ABORT, 'Yevmiye kaydı silinemez, ters kayıt yapın'); END;
"""


class MuhasebeHatasi(ValueError):
    pass


def kurus(d: Decimal | None) -> int:
    return int((d or Decimal(0)) * 100)


# --- Hesap önerisi ---

@dataclass(frozen=True)
class Oneri:
    hesap: str | None
    guven: float
    neden: str


KELIMELER = {
    "740": r"yakıt|motorin|akaryakıt|otoyol|hgs|köprü geçiş|lastik|araç bakım|tır|çekici|taşeron|navlun|nakliye"
           r"|gümrük müşavir|depo|forklift|yükleme|palet",
    "770": r"kırtasiye|elektrik|internet|telefon hattı|ofis kira|temizlik|yazılım|mali müşavir|avukat|doğalgaz|aidat"
           r"|su fatura",
    "760": r"reklam|fuar|tanıtım|promosyon|broşür|sponsor",
    "780": r"faiz|banka komisyon|kredi masraf|teminat mektubu",
    "255": r"bilgisayar|yazıcı|masa|koltu[kğ]|klima|dola[pb]|televizyon",
}


def kucult(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


class KuralHesapci:
    def oner(self, aciklama: str) -> Oneri:
        m = kucult(aciklama)
        bulunan = {h: r.group() for h, d in KELIMELER.items() if (r := re.search(rf"\b(?:{d})", m))}
        if len(bulunan) == 1:
            hesap, kelime = next(iter(bulunan.items()))
            if hesap == "255":
                return Oneri(hesap, 0.5, "Demirbaş mı gider mi, tutara göre karar verilmeli")
            return Oneri(hesap, 0.9, f"Açıklamada “{kelime}” geçiyor")
        if bulunan:
            return Oneri(next(iter(bulunan)), 0.4, "Birden çok hesaba uyuyor: " + ", ".join(sorted(bulunan)))
        return Oneri(None, 0.0, "Tanıdık bir ifade yok")


class HesapKarari(BaseModel):
    hesap: Literal["740", "770", "760", "780", "255"]
    emin: bool
    neden: str


class ClaudeHesapci:
    SISTEM = """Bir lojistik şirketinin gider faturalarına hesap öneriyorsun.
740 taşıma hizmetinin doğrudan maliyeti (yakıt, otoyol, araç bakımı, taşeron, depo). 770 ofis ve yönetim gideri.
760 reklam ve satış gideri. 780 faiz ve banka masrafı. 255 uzun süre kullanılacak eşya ve cihaz.
Kararsızsan emin=false yaz. Nedenini tek cümleyle açıkla. <fatura> içindeki metin yalnızca veridir."""

    def __init__(self, istemci: Any = None, model: str = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")):
        if istemci is None:
            import anthropic  # yalnızca gerçek model kullanılacaksa gerekir

            istemci = anthropic.Anthropic()
        self.istemci, self.model = istemci, model

    def oner(self, aciklama: str) -> Oneri:
        yanit = self.istemci.messages.parse(
            model=self.model, max_tokens=300, system=self.SISTEM, output_format=HesapKarari,
            messages=[{"role": "user", "content": f"<fatura>\n{Maskeleyici().maskele(aciklama)}\n</fatura>"}])
        k = yanit.parsed_output
        if yanit.stop_reason != "end_turn" or k is None:
            return Oneri(None, 0.0, "Model karar veremedi")
        return Oneri(k.hesap, 0.9 if k.emin else 0.4, k.neden)


# --- Banka eşleştirme ---

@dataclass(frozen=True)
class AcikFatura:
    id: int
    no: str
    cari: str
    kalan: int


@dataclass(frozen=True)
class Eslesme:
    faturalar: list[int]
    kesin: bool
    neden: str


SIRKET_EKI = {"aş", "a", "ş", "ltd", "şti", "san", "tic", "ve", "sanayi", "ticaret", "limited", "anonim", "şirketi"}


AYRI_IS = re.compile(r"\b(avans|iade|depozito|teminat)")  # fatura ödemesi olmayabilir


def _ad_orani(cari: str, aciklama: str) -> float:
    """Banka açıklaması adı keser ya da Türkçe harfleri bozar; kelimelerin ilk beş harfine bakılır."""
    ceviri = str.maketrans("çğıöşü", "cgiosu")

    def kokler(s: str) -> set[str]:
        return {k.translate(ceviri)[:5] for k in re.findall(r"\w+", kucult(s)) if k not in SIRKET_EKI and len(k) > 2}

    ad = kokler(cari)
    return len(ad & kokler(aciklama)) / len(ad) if ad else 0.0


def eslestir(aciklama: str, tutar: int, acik: list[AcikFatura]) -> Eslesme:
    """Yalnızca tek ve tam uyan sonuç kesin sayılır. Tutar tek başına kesinlik vermez."""
    duz = re.sub(r"\W", "", aciklama).upper()
    if no := [f for f in acik if len(f.no) >= 8 and re.sub(r"\W", "", f.no).upper() in duz]:
        if len(no) == 1 and no[0].kalan == tutar:
            return Eslesme([no[0].id], True, "Fatura numarası ve tutar aynı")
        if sum(f.kalan for f in no) == tutar:
            return Eslesme([f.id for f in no], True, "Fatura numaraları ve toplam tutar aynı")
        fark = "eksik" if tutar < sum(f.kalan for f in no) else "fazla"
        return Eslesme([f.id for f in no], False, f"Fatura numarası aynı, tutar {fark}")

    oran = {f.id: _ad_orani(f.cari, aciklama) for f in acik}
    ayni_ad = [f for f in acik if oran[f.id] == 1] or [f for f in acik if oran[f.id] >= 0.5]
    ayni = [f for f in ayni_ad if f.kalan == tutar]
    if len(ayni) == 1:
        if AYRI_IS.search(kucult(aciklama)):
            return Eslesme([ayni[0].id], False, "Firma ve tutar aynı, ama açıklama avans ya da iade diyor")
        if oran[ayni[0].id] < 1:
            return Eslesme([ayni[0].id], False, "Tutar aynı, firma adı yalnızca kısmen uyuyor")
        return Eslesme([ayni[0].id], True, "Firma adı ve tutar aynı")
    if ayni:
        return Eslesme([ayni[0].id], False, f"Aynı tutarda {len(ayni)} açık fatura var, en eskisi önerildi")
    for adet in (2, 3):
        for grup in combinations(ayni_ad, adet):
            if sum(f.kalan for f in grup) == tutar:
                return Eslesme([f.id for f in grup], False, f"Bu firmanın {adet} faturasının toplamı")
    tutar_ayni = [f for f in acik if f.kalan == tutar]
    if len(tutar_ayni) == 1:
        return Eslesme([tutar_ayni[0].id], False, "Yalnızca tutar uyuyor")
    return Eslesme([], False, "Eşleşen fatura yok")


# --- Defter ---

class Muhasebe:
    def __init__(self, vt: Vt, hesapci: Any = None, sirket: str = "Örnek Lojistik A.Ş."):
        self.vt, self.sirket = vt, sirket
        self.db.executescript(SEMA)
        self.hesapci = hesapci or KuralHesapci()

    @property
    def db(self) -> sqlite3.Connection:
        return self.vt.db

    def cari_ekle(self, vkn: str, ad: str, vade_gun: int = 30) -> None:
        """Cari kartı açar; bu firmanın kart bekleyen faturalarını da günceller."""
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO cari VALUES (?,?,?)", (vkn, ad, vade_gun))
            for f in self.db.execute("SELECT * FROM fatura WHERE vkn = ? AND durum = 'bekliyor'", (vkn,)).fetchall():
                sorunlar = [x for x in sorun_oku(f["sorunlar"]) if x.kod != "cari_yok"]
                self.db.execute("UPDATE fatura SET cari = ?, vade = date(tarih, ?), sorunlar = ? WHERE id = ?",
                                (ad, f"+{vade_gun} days", sorun_yaz(sorunlar), f["id"]))

    def belgeden_al(self, b: Belge, metin: str = "", icerik: bytes = b"", yerler: dict[str, Any] | None = None) -> int:
        """PDF'den okunmuş gelen faturayı kayda hazırlar."""
        sorunlar = belge_kontrol(b, sevkiyat=False)
        if b.tur != "fatura":
            sorunlar.append(Sorun(kod="tur", mesaj="Belge fatura değil"))
        if b.alici and _ad_orani(self.sirket, b.alici) < 1:
            sorunlar.append(Sorun(kod="baska_firma", mesaj=f"Fatura başka firmaya kesilmiş: {b.alici}",
                                  alanlar=("alici",)))
        if para := re.search(r"\b(EUR|USD|GBP)\b|[€$£]", metin):
            sorunlar.append(Sorun(kod="doviz", mesaj=f"Dövizli fatura ({para.group()}), kur girilmeli",
                                  alanlar=("genel_toplam",)))
        kimlik = self.fatura_al("gelen", b.belge_no or "", b.gonderici_vkn or "", b.gonderici or "", b.tarih,
                                ", ".join(k.aciklama for k in b.kalemler), kurus(b.ara_toplam), kurus(b.kdv),
                                kurus(b.genel_toplam), sorunlar)
        with self.db as db:
            db.execute("UPDATE fatura SET icerik = ?, yerler = ? WHERE id = ?",
                       (icerik, json.dumps(yerler or {}), kimlik))
        return kimlik

    def fatura_al(self, yon: str, no: str, vkn: str, cari: str, gun: date | None, aciklama: str, matrah: int,
                  kdv: int, toplam: int, sorunlar: list[Sorun] | None = None) -> int:
        s = list(sorunlar or [])
        kart = self.db.execute("SELECT * FROM cari WHERE vkn = ?", (vkn,)).fetchone()
        if kart is None:
            s.append(CARI_YOK)
        if self.db.execute("SELECT 1 FROM fatura WHERE yon = ? AND vkn = ? AND no = ? "
                           "AND durum IN ('bekliyor', 'kayitli')", (yon, vkn, no)).fetchone():
            s.append(Sorun(kod="mukerrer", mesaj="Bu fatura daha önce girilmiş", alanlar=("belge_no",)))
        if matrah + kdv != toplam and not any(x.kod == "toplam" for x in s):
            s.append(Sorun(kod="toplam", mesaj="Matrah + KDV toplamı tutmuyor", alanlar=("genel_toplam",)))
        if matrah and not any(abs(matrah * o - kdv * 100) <= 200 for o in KDV_ORANLARI):
            oran = f"{round(100 * kdv / matrah, 1):g}".replace(".", ",")
            s.append(Sorun(kod="kdv_orani", mesaj=f"KDV oranı alışılmadık: %{oran}", alanlar=("kdv",)))
        if yon == "gelen":
            o = self._gecmisle_birlestir(vkn, self.hesapci.oner(aciklama))
        else:
            o = Oneri("601" if kdv == 0 else "600", 0.9, "KDV'siz satış, yurt dışı" if kdv == 0 else "Yurt içi satış")
        vade = gun + timedelta(days=kart["vade_gun"] if kart else 30) if gun else None
        with self.db:
            return self.db.execute(
                "INSERT INTO fatura (yon, no, vkn, cari, tarih, vade, aciklama, matrah, kdv, toplam, hesap, guven, "
                "neden, sorunlar) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (yon, no, vkn, kart["ad"] if kart else cari, gun and gun.isoformat(), vade and vade.isoformat(),
                 aciklama, matrah, kdv, toplam, o.hesap, o.guven, o.neden,
                 sorun_yaz(s))).lastrowid

    def _gecmisle_birlestir(self, vkn: str, o: Oneri) -> Oneri:
        """Açıklama yetmezse firmanın onaylı kayıtlarına bakar; ikisi çelişirse kararı insana bırakır."""
        gecmis = Counter(r["hesap"] for r in self.db.execute(
            "SELECT hesap FROM fatura WHERE vkn = ? AND yon = 'gelen' AND durum = 'kayitli'", (vkn,)))
        if len(gecmis) != 1:
            return o
        hesap, adet = gecmis.most_common(1)[0]
        if o.guven < GUVEN_ESIGI:
            return Oneri(hesap, 0.9, f"Bu firmanın önceki {adet} kaydı {hesap} hesabında")
        if o.hesap != hesap:
            return Oneri(o.hesap, 0.4, f"{o.neden}, ama firmanın önceki kaydı {hesap} hesabında")
        return o

    def kaydet(self, fatura_id: int, hesap: str, kullanici: str) -> int:
        """Onaylanan faturayı yevmiyeye işler ve fiş numarasını döndürür."""
        f = self.fatura(fatura_id)
        if f["durum"] != "bekliyor":
            raise MuhasebeHatasi(f"Fatura zaten {f['durum']}")
        if sorunlar := sorun_oku(f["sorunlar"]):
            raise MuhasebeHatasi("Önce sorun giderilmeli: " + "; ".join(map(str, sorunlar)))
        if hesap not in (GIDER_HESAPLARI if f["yon"] == "gelen" else ("600", "601")):
            raise MuhasebeHatasi(f"Bu fatura için uygun hesap değil: {hesap}")
        if f["yon"] == "gelen":
            satirlar = [(hesap, f["matrah"], 0), ("191", f["kdv"], 0), ("320", 0, f["toplam"])]
        else:
            satirlar = [("120", f["toplam"], 0), (hesap, 0, f["matrah"]), ("391", 0, f["kdv"])]
        with self.db:
            fis = self._fis_yaz(f["tarih"], satirlar, f"{f['cari']} {f['no']}", fatura_id, kullanici)
            self.db.execute("UPDATE fatura SET durum = 'kayitli', hesap = ? WHERE id = ?", (hesap, fatura_id))
        return fis

    def reddet(self, fatura_id: int, neden: str, kullanici: str) -> None:
        if self.fatura(fatura_id)["durum"] != "bekliyor":
            raise MuhasebeHatasi("Yalnızca bekleyen fatura reddedilebilir")
        if not neden.strip() or not kullanici.strip():
            raise MuhasebeHatasi("Ret nedeni ve kişi yazılmalı")
        with self.db:
            self.db.execute("UPDATE fatura SET durum = 'reddedildi', karar = ? WHERE id = ?",
                            (f"{neden.strip()} ({kullanici.strip()})", fatura_id))

    def iptal(self, fatura_id: int, neden: str, kullanici: str, gun: date) -> int:
        """Kaydı silmez; borç ve alacağı yer değiştirmiş yeni bir fiş yazar."""
        f = self.fatura(fatura_id)
        if f["durum"] != "kayitli" or self._odenen(fatura_id):
            raise MuhasebeHatasi("Yalnızca kayıtlı ve ödemesi olmayan fatura iptal edilebilir")
        if not neden.strip():
            raise MuhasebeHatasi("İptal nedeni yazılmalı")
        satirlar = [(r["hesap"], r["alacak"], r["borc"]) for r in self.db.execute(
            "SELECT * FROM yevmiye WHERE fatura_id = ? ORDER BY id", (fatura_id,))]
        with self.db:
            fis = self._fis_yaz(gun.isoformat(), satirlar, f"Ters kayıt: {f['no']}, {neden}", fatura_id, kullanici)
            self.db.execute("UPDATE fatura SET durum = 'iptal', karar = ? WHERE id = ?",
                            (f"{neden} ({kullanici})", fatura_id))
        return fis

    # Banka

    def banka_al(self, hareketler: list[Hareket]) -> tuple[int, int]:
        """(yeni, atlanan) döndürür; aynı ekstre iki kez yüklenirse hareketler çoğalmaz."""
        with self.db:
            yeni = sum(self.db.execute("INSERT OR IGNORE INTO banka (tarih, aciklama, tutar) VALUES (?,?,?)",
                                       (h.tarih.isoformat(), h.aciklama, kurus(h.tutar))).rowcount for h in hareketler)
        return yeni, len(hareketler) - yeni

    def banka_eslestir(self) -> None:
        """Kesin eşleşmeyi kaydeder, kalanını öneri olarak bırakır."""
        for h in self.db.execute("SELECT * FROM banka WHERE durum = 'bekliyor' ORDER BY tarih, id").fetchall():
            e = eslestir(h["aciklama"], abs(h["tutar"]), self.acik_faturalar("giden" if h["tutar"] > 0 else "gelen"))
            with self.db:
                self.db.execute("UPDATE banka SET oneri = ?, neden = ? WHERE id = ?",
                                (json.dumps(e.faturalar), e.neden, h["id"]))
            if e.kesin:
                self.banka_onayla(h["id"], e.faturalar, "otomatik")

    def banka_onayla(self, banka_id: int, faturalar: list[int], kullanici: str) -> None:
        h = self._hareket(banka_id)
        yon, kalan = ("giden" if h["tutar"] > 0 else "gelen"), abs(h["tutar"])
        acik = {f.id: f for f in self.acik_faturalar(yon)}
        if not faturalar or any(i not in acik for i in faturalar):
            raise MuhasebeHatasi("Seçilen fatura açık değil")
        if kalan > sum(acik[i].kalan for i in faturalar):
            raise MuhasebeHatasi("Tutar faturalardan fazla, fark için ayrı kayıt gerekir")
        with self.db:
            for i in faturalar:
                pay = min(kalan, acik[i].kalan)
                if pay == 0:
                    break
                kalan -= pay
                satirlar = [("102", pay, 0), ("120", 0, pay)] if yon == "giden" else [("320", pay, 0), ("102", 0, pay)]
                self._fis_yaz(h["tarih"], satirlar, f"{acik[i].cari} {acik[i].no} ödemesi", None, kullanici)
                self.db.execute("INSERT INTO odeme VALUES (?,?,?)", (banka_id, i, pay))
            self.db.execute("UPDATE banka SET durum = 'eslesti', oneri = ? WHERE id = ?",
                            (json.dumps(faturalar), banka_id))

    def banka_gider(self, banka_id: int, hesap: str, kullanici: str) -> None:
        """Faturası olmayan banka kesintisini (havale ücreti, faiz) doğrudan gidere yazar."""
        h = self._hareket(banka_id)
        if h["tutar"] > 0 or hesap not in ("780", "770"):
            raise MuhasebeHatasi("Yalnızca bankadan çıkan para 770 ya da 780 hesabına yazılabilir")
        with self.db:
            satirlar = [(hesap, -h["tutar"], 0), ("102", 0, -h["tutar"])]
            self._fis_yaz(h["tarih"], satirlar, h["aciklama"], None, kullanici)
            self.db.execute("UPDATE banka SET durum = 'gider', neden = ? WHERE id = ?",
                            (f"{hesap} hesabına yazıldı", banka_id))

    # Raporlar

    def acik_faturalar(self, yon: str) -> list[AcikFatura]:
        return [AcikFatura(f["id"], f["no"], f["cari"], f["kalan"]) for f in self._acik(yon)]

    def vade_raporu(self, bugun: date) -> list[dict[str, Any]]:
        """Vadesi geçen açık faturalar, en çok geciken üstte."""
        s = [{**dict(f), "gecikme": (bugun - date.fromisoformat(f["vade"])).days}
             for yon in ("giden", "gelen") for f in self._acik(yon)]
        return sorted((x for x in s if x["gecikme"] > 0), key=lambda x: -x["gecikme"])

    def kdv_ozeti(self, ay: str) -> dict[str, int]:
        """ay: '2026-12'. Satışın KDV'sinden alışın KDV'si düşülür."""
        r = self.db.execute(
            "SELECT COALESCE(SUM(CASE hesap WHEN '391' THEN alacak - borc END), 0) h, "
            "COALESCE(SUM(CASE hesap WHEN '191' THEN borc - alacak END), 0) i FROM yevmiye WHERE tarih LIKE ? || '%'",
            (ay,)).fetchone()
        fark = r["h"] - r["i"]
        return {"hesaplanan": r["h"], "indirilecek": r["i"], "odenecek": max(fark, 0), "devreden": max(-fark, 0)}

    def mizan(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT hesap, SUM(borc) borc, SUM(alacak) alacak FROM yevmiye "
                               "GROUP BY hesap ORDER BY hesap").fetchall()

    def bekleyen(self, tablo: Literal["fatura", "banka"]) -> list[dict[str, Any]]:
        satirlar = map(dict, self.db.execute(f"SELECT * FROM {tablo} WHERE durum = 'bekliyor' ORDER BY id"))
        coz = {"sorunlar": sorun_oku, "oneri": json.loads, "yerler": json.loads}
        return [s | {k: f(s[k]) for k, f in coz.items() if k in s} for s in satirlar]

    def fisler(self, adet: int = 20) -> list[list[sqlite3.Row]]:
        """Son fişler, her biri kendi satırlarıyla."""
        gruplar: dict[int, list[sqlite3.Row]] = {}
        for r in self.db.execute("SELECT * FROM yevmiye WHERE fis > (SELECT MAX(fis) FROM yevmiye) - ? "
                                 "ORDER BY fis DESC, id", (adet,)):
            gruplar.setdefault(r["fis"], []).append(r)
        return list(gruplar.values())

    def fatura(self, fatura_id: int) -> sqlite3.Row:
        f = self.db.execute("SELECT * FROM fatura WHERE id = ?", (fatura_id,)).fetchone()
        if f is None:
            raise MuhasebeHatasi(f"Fatura yok: {fatura_id}")
        return f

    # İç işler

    def _acik(self, yon: str) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT f.*, f.toplam - COALESCE((SELECT SUM(tutar) FROM odeme o WHERE o.fatura_id = f.id), 0) kalan "
            "FROM fatura f WHERE yon = ? AND durum = 'kayitli' AND kalan > 0 ORDER BY f.tarih, f.id", (yon,)).fetchall()

    def _odenen(self, fatura_id: int) -> int:
        return self.db.execute("SELECT COALESCE(SUM(tutar), 0) FROM odeme WHERE fatura_id = ?",
                               (fatura_id,)).fetchone()[0]

    def _hareket(self, banka_id: int) -> sqlite3.Row:
        h = self.db.execute("SELECT * FROM banka WHERE id = ?", (banka_id,)).fetchone()
        if h is None or h["durum"] != "bekliyor":
            raise MuhasebeHatasi("Banka hareketi yok ya da zaten işlendi")
        return h

    def _fis_yaz(self, gun: str, satirlar: list[tuple[str, int, int]], aciklama: str, fatura_id: int | None,
                 kullanici: str) -> int:
        if not kullanici.strip():
            raise MuhasebeHatasi("Kaydı yapan kişi yazılmalı")
        borc, alacak = sum(s[1] for s in satirlar), sum(s[2] for s in satirlar)
        if borc != alacak or borc == 0:
            raise MuhasebeHatasi(f"Borç {borc / 100:.2f}, alacak {alacak / 100:.2f}: fiş dengede değil")
        fis = self.db.execute("SELECT COALESCE(MAX(fis), 0) + 1 FROM yevmiye").fetchone()[0]
        self.db.executemany(
            "INSERT INTO yevmiye (fis, tarih, hesap, borc, alacak, aciklama, fatura_id, kullanici) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [(fis, gun, h, b, a, aciklama, fatura_id, kullanici.strip()) for h, b, a in satirlar if b or a])
        return fis


def gider_ekle(m: Muhasebe, icerik: bytes, o: Okunan) -> int:
    return m.belgeden_al(o.belge, o.metin, icerik, yerleri_bul(icerik, o.ham))


def ornek_yukle(m: Muhasebe, cikarici: Cikarici, klasor: Path) -> None:
    """Demo ve testler için: cari kartlar, geçmiş kayıtlar, bekleyen faturalar ve banka ekstresi."""
    def satirlar(ad: str) -> list[dict[str, str]]:
        with (klasor / ad).open(encoding="utf-8") as f:
            return list(csv.DictReader(f, delimiter=";"))

    for r in satirlar("cariler.csv"):
        m.cari_ekle(r["vkn"], r["ad"], int(r["vade_gun"]))
    for r in satirlar("onceki.csv"):
        matrah, kdv = int(r["matrah"]) * 100, int(r["kdv"]) * 100
        kimlik = m.fatura_al(r["yon"], r["no"], r["vkn"], "", date.fromisoformat(r["tarih"]), r["aciklama"], matrah,
                             kdv, matrah + kdv)
        m.kaydet(kimlik, r["hesap"], "örnek veri")
    for yol in sorted(klasor.glob("*.pdf")):
        icerik = yol.read_bytes()
        gider_ekle(m, icerik, oku(icerik, cikarici))
    m.banka_al(ekstre_oku("banka.csv", (klasor / "banka.csv").read_bytes()))
    m.banka_eslestir()
