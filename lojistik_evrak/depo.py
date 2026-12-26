"""Belgeleri saklar ve durumlarını yönetir.

Durumlar:  otomatik  kontrollerin hepsinden geçti
           inceleme  en az bir sorun var, insan bakmalı
           onaylandi insan düzeltip onayladı
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from .cikarim import Cikarici, pdf_metni, tekrar_denemeli
from .dogrulama import belge_kontrol, sevkiyat_kontrol
from .modeller import CEVIRICI, Belge, cevir, goster

SEMA = """
CREATE TABLE IF NOT EXISTS belge (
  id INTEGER PRIMARY KEY, ozet TEXT UNIQUE, dosya TEXT, icerik BLOB, metin TEXT,
  sevkiyat_no TEXT, veri TEXT, sorunlar TEXT, durum TEXT, eklenme TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS gecmis (
  id INTEGER PRIMARY KEY, belge_id INTEGER, zaman TEXT DEFAULT CURRENT_TIMESTAMP, olay TEXT, ayrinti TEXT);
"""


class Depo:
    def __init__(self, yol: str = ":memory:"):
        self.db = sqlite3.connect(yol, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SEMA)

    def isle(self, dosya: str, icerik: bytes, cikarici: Cikarici) -> tuple[int, bool]:
        """Belgeyi okur ve kaydeder. (id, yeni mi) döndürür; aynı dosya iki kez eklenmez."""
        ozet = hashlib.sha256(icerik).hexdigest()
        if var := self.db.execute("SELECT id FROM belge WHERE ozet = ?", (ozet,)).fetchone():
            return var["id"], False
        metin = pdf_metni(icerik)
        ham, sorunlar, deneme = tekrar_denemeli(cikarici, metin, lambda h: belge_kontrol(cevir(h)))
        belge = cevir(ham)
        durum = "inceleme" if sorunlar else "otomatik"
        imlec = self.db.execute(
            "INSERT INTO belge (ozet, dosya, icerik, metin, sevkiyat_no, veri, sorunlar, durum) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (ozet, dosya, icerik, metin, belge.sevkiyat_no, belge.model_dump_json(),
             json.dumps(sorunlar, ensure_ascii=False), durum))
        self._gecmis(imlec.lastrowid, "okundu", f"{deneme} deneme, durum: {durum}")
        self.db.commit()
        return imlec.lastrowid, True

    def onayla(self, belge_id: int, duzeltmeler: dict[str, str]) -> list[str]:
        """İnsan düzeltmesini uygular. Hâlâ sorun varsa onaylamaz ve sorunları döndürür."""
        eski = self.getir(belge_id)["belge"]
        yeni, degisen = {}, []
        for alan, metin in duzeltmeler.items():
            if alan not in CEVIRICI:
                raise ValueError(f"Bilinmeyen alan: {alan}")
            onceki = goster(getattr(eski, alan))
            # Yalnızca değişen alan yeniden çevrilir; dokunulmayan değer olduğu gibi kalır.
            if metin.strip().splitlines() != onceki.splitlines():
                yeni[alan] = CEVIRICI[alan](metin.strip())
                degisen.append(f"{alan}: {onceki or 'boş'} → {metin.strip() or 'boş'}")
        belge = Belge.model_validate(eski.model_copy(update=yeni).model_dump())
        sorunlar = belge_kontrol(belge)
        self.db.execute("UPDATE belge SET veri = ?, sevkiyat_no = ?, sorunlar = ?, durum = ? WHERE id = ?",
                        (belge.model_dump_json(), belge.sevkiyat_no, json.dumps(sorunlar, ensure_ascii=False),
                         "inceleme" if sorunlar else "onaylandi", belge_id))
        self._gecmis(belge_id, "düzeltildi" if sorunlar else "onaylandı", "; ".join(degisen) or "değişiklik yok")
        self.db.commit()
        return sorunlar

    def getir(self, belge_id: int) -> dict[str, Any]:
        s = self.db.execute("SELECT * FROM belge WHERE id = ?", (belge_id,)).fetchone()
        if s is None:
            raise KeyError(belge_id)
        return _satir(s)

    def listele(self) -> list[dict[str, Any]]:
        return [_satir(s) for s in self.db.execute("SELECT * FROM belge ORDER BY sevkiyat_no IS NULL, sevkiyat_no, id")]

    def sevkiyatlar(self) -> list[dict[str, Any]]:
        gruplar: dict[str, list[dict[str, Any]]] = {}
        for s in self.listele():
            gruplar.setdefault(s["sevkiyat_no"] or "Eşleşmeyen belgeler", []).append(s)
        return [{"no": no, "belgeler": b,
                 "sorunlar": sevkiyat_kontrol([x["belge"] for x in b]) if no.startswith("SVK") else []}
                for no, b in gruplar.items()]

    def gecmis(self, belge_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM gecmis WHERE belge_id = ? ORDER BY id", (belge_id,)).fetchall()

    def _gecmis(self, belge_id: int | None, olay: str, ayrinti: str) -> None:
        self.db.execute("INSERT INTO gecmis (belge_id, olay, ayrinti) VALUES (?,?,?)", (belge_id, olay, ayrinti))


def _satir(s: sqlite3.Row) -> dict[str, Any]:
    d = dict(s)
    d["belge"] = Belge.model_validate_json(d.pop("veri"))
    d["sorunlar"] = json.loads(d["sorunlar"])
    return d
