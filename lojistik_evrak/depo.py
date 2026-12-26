"""Sevkiyat belgelerini saklar ve durumlarını yönetir.

Durumlar:  otomatik  kontrollerin hepsinden geçti
           inceleme  en az bir sorun var, insan bakmalı
           onaylandi insan düzeltti ya da gerekçesini yazıp olduğu gibi kabul etti
           gecersiz  yeni sürümü geldi ya da elle geçersiz sayıldı
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .cikarim import Cikarici, ClaudeCikarici, MetinYok, pdf_metni, tekrar_denemeli
from .dogrulama import Sorun, belge_kontrol, sevkiyat_kontrol
from .modeller import CEVIRICI, Belge, HamBelge, cevir, goster
from .vt import KayitYok, Vt
from .yer import yerleri_bul

SEMA = """
CREATE TABLE IF NOT EXISTS belge (
  id INTEGER PRIMARY KEY, ozet TEXT UNIQUE, dosya TEXT, icerik BLOB, metin TEXT, sevkiyat_no TEXT, veri TEXT,
  yerler TEXT, sorunlar TEXT, durum TEXT, kabul TEXT DEFAULT '', eklenme TEXT);
CREATE TABLE IF NOT EXISTS gecmis (
  id INTEGER PRIMARY KEY, belge_id INTEGER, zaman TEXT, kim TEXT, olay TEXT, ayrinti TEXT);
CREATE TABLE IF NOT EXISTS sevkiyat_karari (sevkiyat_no TEXT PRIMARY KEY, sorunlar TEXT, neden TEXT, kim TEXT);
"""


class DepoHatasi(ValueError):
    pass


@dataclass(frozen=True)
class Okunan:
    """Bir PDF'in okunmuş ama henüz kaydedilmemiş hâli."""

    metin: str
    ham: HamBelge
    belge: Belge
    deneme: int


def oku(icerik: bytes, cikarici: Cikarici) -> Okunan:
    try:
        kaynak: str | bytes = pdf_metni(icerik)
    except MetinYok:
        if not isinstance(cikarici, ClaudeCikarici):
            raise
        kaynak = icerik
    ham, _, deneme = tekrar_denemeli(cikarici, kaynak, lambda h: belge_kontrol(cevir(h)))
    metin = kaynak if isinstance(kaynak, str) else ""
    return Okunan(metin, ham, cevir(ham), deneme)


def simdi() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M")


def sorun_yaz(sorunlar: list[Sorun]) -> str:
    return json.dumps([s.model_dump() for s in sorunlar], ensure_ascii=False)


def sorun_oku(metin: str) -> list[Sorun]:
    return [Sorun(**s) for s in json.loads(metin)]


class Depo:
    def __init__(self, vt: Vt | None = None):
        self.vt = vt or Vt(":memory:", "")
        self.vt.db.executescript(SEMA)

    @property
    def db(self) -> sqlite3.Connection:
        return self.vt.db

    def isle(self, dosya: str, icerik: bytes, cikarici: Cikarici, kim: str = "program") -> tuple[int, bool]:
        """Belgeyi okur ve kaydeder. (id, yeni mi) döndürür; aynı dosya iki kez eklenmez."""
        if var := self.var_mi(icerik):
            return var, False
        return self.ekle(dosya, icerik, oku(icerik, cikarici), kim), True

    def var_mi(self, icerik: bytes) -> int | None:
        r = self.db.execute("SELECT id FROM belge WHERE ozet = ?", (hashlib.sha256(icerik).hexdigest(),)).fetchone()
        return r["id"] if r else None

    def ekle(self, dosya: str, icerik: bytes, o: Okunan, kim: str = "program") -> int:
        sorunlar = belge_kontrol(o.belge)
        durum = "inceleme" if sorunlar else "otomatik"
        with self.db as db:
            yeni = db.execute(
                "INSERT INTO belge (ozet, dosya, icerik, metin, sevkiyat_no, veri, yerler, sorunlar, durum, eklenme) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (hashlib.sha256(icerik).hexdigest(), dosya, icerik, o.metin, o.belge.sevkiyat_no,
                 o.belge.model_dump_json(), json.dumps(yerleri_bul(icerik, o.ham)), sorun_yaz(sorunlar), durum,
                 simdi())).lastrowid
            self._gecmis(yeni, kim, "okundu", f"{o.deneme} deneme, durum: {durum}")
            self._eskiyi_kaldir(yeni, o.belge)
        return yeni

    def _eskiyi_kaldir(self, yeni: int, b: Belge) -> None:
        """Aynı numaralı belgenin düzeltilmişi gelince eskisi karşılaştırmadan çıkar."""
        if not b.sevkiyat_no or not b.belge_no:
            return
        for r in self.db.execute("SELECT id, veri FROM belge WHERE sevkiyat_no = ? AND id != ? AND durum != 'gecersiz'",
                                 (b.sevkiyat_no, yeni)).fetchall():
            e = Belge.model_validate_json(r["veri"])
            if (e.tur, e.belge_no) == (b.tur, b.belge_no):
                self.db.execute("UPDATE belge SET durum = 'gecersiz' WHERE id = ?", (r["id"],))
                self._gecmis(r["id"], "program", "geçersiz", "Düzeltilmiş sürümü yüklendi")

    def onayla(self, belge_id: int, duzeltmeler: dict[str, str], kim: str = "") -> list[Sorun]:
        """İnsan düzeltmesini uygular. Hâlâ sorun varsa onaylamaz ve sorunları döndürür."""
        eski = self.getir(belge_id)["belge"]
        yeni, degisen = {}, []
        for alan, metin in duzeltmeler.items():
            if alan == "tur" and metin in ("fatura", "irsaliye", "gumruk"):
                if metin != eski.tur:
                    yeni["tur"] = metin
                    degisen.append(f"belge türü: {eski.tur} → {metin}")
                continue
            if alan not in CEVIRICI:
                raise ValueError(f"Bilinmeyen alan: {alan}")
            onceki = goster(getattr(eski, alan))
            # Yalnızca değişen alan yeniden çevrilir; dokunulmayan değer olduğu gibi kalır.
            if metin.strip().splitlines() != onceki.splitlines():
                yeni[alan] = CEVIRICI[alan](metin.strip())
                degisen.append(f"{alan}: {onceki or 'boş'} → {metin.strip() or 'boş'}")
        belge = Belge.model_validate(eski.model_copy(update=yeni).model_dump())
        sorunlar = belge_kontrol(belge)
        with self.db as db:
            db.execute("UPDATE belge SET veri = ?, sevkiyat_no = ?, sorunlar = ?, durum = ?, kabul = '' WHERE id = ?",
                       (belge.model_dump_json(), belge.sevkiyat_no, sorun_yaz(sorunlar),
                        "inceleme" if sorunlar else "onaylandi", belge_id))
            self._gecmis(belge_id, kim, "düzeltildi" if sorunlar else "onaylandı",
                         "; ".join(degisen) or "değişiklik yok")
        return sorunlar

    def kabul(self, belge_id: int, neden: str, kim: str) -> None:
        """Belge hatalı ama işlem sürecek: gerekçe yazılmadan olmaz, sorun kaydı silinmez."""
        if not neden.strip():
            raise DepoHatasi("Neden kabul ettiğini yaz")
        self.getir(belge_id)
        with self.db as db:
            db.execute("UPDATE belge SET durum = 'onaylandi', kabul = ? WHERE id = ?",
                       (f"{neden.strip()} ({kim})", belge_id))
            self._gecmis(belge_id, kim, "olduğu gibi kabul edildi", neden.strip())

    def gecersiz(self, belge_id: int, kim: str, geri: bool = False) -> None:
        b = self.getir(belge_id)
        durum = ("inceleme" if b["sorunlar"] else "otomatik") if geri else "gecersiz"
        with self.db as db:
            db.execute("UPDATE belge SET durum = ? WHERE id = ?", (durum, belge_id))
            self._gecmis(belge_id, kim, "geri alındı" if geri else "geçersiz", "Elle")

    def sevkiyat_kabul(self, no: str, neden: str, kim: str) -> None:
        """Belgeler arası farkı gerekçeyle kapatır. Fark değişirse karar kendiliğinden düşer."""
        if not neden.strip():
            raise DepoHatasi("Neden kabul ettiğini yaz")
        s = self.sevkiyat(no)
        with self.db as db:
            db.execute("INSERT OR REPLACE INTO sevkiyat_karari VALUES (?,?,?,?)",
                       (no, sorun_yaz(s["sorunlar"]), neden.strip(), kim))

    def getir(self, belge_id: int) -> dict[str, Any]:
        r = self.db.execute("SELECT * FROM belge WHERE id = ?", (belge_id,)).fetchone()
        if r is None:
            raise KayitYok(belge_id)
        return _satir(r)

    def listele(self, gecersiz: bool = False) -> list[dict[str, Any]]:
        return [_satir(r) for r in self.db.execute(
            "SELECT id, dosya, sevkiyat_no, veri, yerler, sorunlar, durum, kabul, eklenme FROM belge "
            f"WHERE durum {'=' if gecersiz else '!='} 'gecersiz' ORDER BY sevkiyat_no IS NULL, sevkiyat_no, id")]

    def sevkiyatlar(self) -> list[dict[str, Any]]:
        """no=None olan grup, sevkiyat numarası okunamayan belgelerdir."""
        kararlar = {r["sevkiyat_no"]: r for r in self.db.execute("SELECT * FROM sevkiyat_karari")}
        gruplar: dict[str | None, list[dict[str, Any]]] = {}
        for b in self.listele():
            gruplar.setdefault(b["sevkiyat_no"], []).append(b)
        sonuc = []
        for no, b in gruplar.items():
            sorunlar = sevkiyat_kontrol([x["belge"] for x in b]) if no else []
            k = kararlar.get(no)
            karar = f"{k['neden']} ({k['kim']})" if k and sorunlar and k["sorunlar"] == sorun_yaz(sorunlar) else ""
            acik = (bool(sorunlar) and not karar) or any(x["durum"] == "inceleme" for x in b)
            sonuc.append({"no": no, "belgeler": b, "sorunlar": sorunlar, "karar": karar, "acik": acik})
        return sonuc

    def sevkiyat(self, no: str) -> dict[str, Any]:
        s = next((s for s in self.sevkiyatlar() if s["no"] == no), None)
        if s is None:
            raise KayitYok(no)
        return s

    def gecmis(self, belge_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM gecmis WHERE belge_id = ? ORDER BY id", (belge_id,)).fetchall()

    def _gecmis(self, belge_id: int | None, kim: str, olay: str, ayrinti: str) -> None:
        self.db.execute("INSERT INTO gecmis (belge_id, zaman, kim, olay, ayrinti) VALUES (?,?,?,?,?)",
                        (belge_id, simdi(), kim, olay, ayrinti))


def _satir(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["belge"] = Belge.model_validate_json(d.pop("veri"))
    d["sorunlar"], d["yerler"] = sorun_oku(d["sorunlar"]), json.loads(d["yerler"])
    return d
