"""Web arayüzü ve JSON API. Başlatmak için: python -m lojistik_evrak"""

from __future__ import annotations

import io
import os
import tempfile
from collections import Counter
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from flask import Flask, Response, flash, g, redirect, render_template, request, url_for
from openpyxl import Workbook
from werkzeug.exceptions import HTTPException, NotFound

from .cikarim import Cikarici, CikarimHatasi, varsayilan_cikarici
from .depo import Depo, DepoHatasi, Okunan, oku
from .dogrulama import AD, miktar_toplami
from .ekstre import EkstreHatasi, ekstre_oku
from .hesap import giris_kur, yonetici_ister
from .modeller import CEVIRICI, goster
from .muhasebe import (
    GIDER_HESAPLARI,
    GUVEN_ESIGI,
    HESAPLAR,
    Muhasebe,
    MuhasebeHatasi,
    _ad_orani,
    gider_ekle,
    ornek_yukle,
)
from .rehber import BELGE, Is, isler
from .vt import KayitYok, Vt
from .yer import sayfa_resmi, sayfa_sayisi

ALAN_ADI = AD | {"kalemler": "Kalemler (tanım; miktar; fiyat; tutar)"}
DURUM_ADI = {"otomatik": "Sorunsuz", "inceleme": "Sorun var", "onaylandi": "Onaylandı", "gecersiz": "Geçersiz"}
ORNEKLER = Path(__file__).parent.parent / "ornekler"
ORNEK_GUN = date(2026, 12, 28)  # örnek belgeler Aralık 2026 tarihli, demo o güne göre çalışır


def tl(kurus: int) -> str:
    return f"{kurus / 100:,.2f}".translate(str.maketrans(",.", ".,"))


def uygulama(klasor: Path, kurulum_kodu: str = "", demo: bool = False, cikarici: Cikarici | None = None,
             bugun: date | None = None) -> tuple[Flask, Vt]:
    """cikarici ve bugun yalnızca testte verilir."""
    app = Flask(__name__)
    vt = Vt(klasor / "evrak.db", "")
    depo = Depo(vt)
    giris_kur(app, vt, klasor, kurulum_kodu, demo)
    app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
    if demo:
        vt.ayar_yaz("kurum", "Örnek Lojistik A.Ş.")

    def kurum() -> str:
        return vt.ayar("kurum", "Örnek Lojistik A.Ş.")

    def defter() -> Muhasebe:
        return Muhasebe(vt, sirket=kurum())

    def okuyucu() -> tuple[Cikarici, str]:
        return (cikarici, "test") if cikarici else varsayilan_cikarici(vt.ayar("claude_anahtari"))

    def gun() -> date:
        return bugun or (ORNEK_GUN if demo or vt.ayar("ornek") else date.today())

    def ornekleri_yukle() -> None:
        vt.ayar_yaz("ornek", "1")
        for yol in sorted(ORNEKLER.glob("*.pdf")):
            depo.isle(yol.name, yol.read_bytes(), okuyucu()[0])
        ornek_yukle(defter(), okuyucu()[0], ORNEKLER / "muhasebe")

    if demo:
        ornekleri_yukle()

    app.jinja_env.globals.update(goster=goster, tl=tl, BELGE=BELGE, DURUM=DURUM_ADI, ALAN=ALAN_ADI, HESAP=HESAPLAR,
                                 gider=GIDER_HESAPLARI, esik=GUVEN_ESIGI, sayfa_sayisi=sayfa_sayisi)
    app.jinja_env.filters["fatura_no"] = lambda i: defter().fatura(i)["no"]

    @app.context_processor
    def ek() -> dict[str, Any]:
        return {"okuma": okuyucu()[1], "gun": gun(), "ornek_var": bool(demo or vt.ayar("ornek"))}

    @app.after_request
    def basliklar(y: Response) -> Response:
        y.headers.setdefault("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "frame-ancestors 'none'; form-action 'self'")
        y.headers["X-Content-Type-Options"] = "nosniff"
        return y

    @app.errorhandler(HTTPException)
    def hata(e: HTTPException) -> Any:
        if request.path.startswith("/api/"):
            return {"hata": e.name}, e.code
        metin = {403: "Bu işlem için yetkin yok.", 404: "Aradığın kayıt burada yok.",
                 413: "Dosyalar çok büyük. Tek seferde en çok 40 MB yükleyebilirsin."}
        return render_template("hata.html", metin=metin.get(e.code or 500, "Beklenmeyen bir sorun oluştu.")), e.code

    @app.errorhandler(MuhasebeHatasi)
    @app.errorhandler(DepoHatasi)
    def islem_hatasi(e: ValueError) -> Any:
        flash(f"{e}. Hiçbir kayıt değişmedi.", "hata")
        return redirect(url_for("muhasebe" if isinstance(e, MuhasebeHatasi) else "bugun_sayfasi"))

    @app.errorhandler(KayitYok)
    def kayit_yok(_: KayitYok) -> Any:
        return hata(NotFound())

    # --- Yükleme: her dosyanın nereye ait olduğuna program karar verir ---

    def gider_mi(o: Okunan) -> bool:
        """Bize kesilmiş ve sevkiyat numarası olmayan fatura, muhasebeye gider."""
        b = o.belge
        return b.tur == "fatura" and not b.sevkiyat_no and bool(b.alici) and _ad_orani(kurum(), b.alici or "") == 1

    def yukle(dosyalar: list[Any]) -> list[dict[str, Any]]:
        sonuc = []
        for d in dosyalar:
            ad, icerik = d.filename or "adsız.pdf", d.read()
            try:
                if ad.lower().endswith((".csv", ".xlsx")):
                    m = defter()
                    yeni, eski = m.banka_al(ekstre_oku(ad, icerik))
                    m.banka_eslestir()
                    sonuc.append({"dosya": ad, "durum": "ekstre", "yeni": yeni, "eski": eski})
                elif var := depo.var_mi(icerik):
                    sonuc.append({"dosya": ad, "durum": "vardi", "id": var})
                elif gider_mi(o := oku(icerik, okuyucu()[0])):
                    sonuc.append({"dosya": ad, "durum": "gider", "fatura": gider_ekle(defter(), icerik, o)})
                else:
                    kimlik = depo.ekle(ad, icerik, o, g.kullanici["ad"])
                    sonuc.append({"dosya": ad, "durum": depo.getir(kimlik)["durum"], "id": kimlik})
            except (CikarimHatasi, EkstreHatasi) as e:
                sonuc.append({"dosya": ad, "hata": str(e)})
        return sonuc

    @app.post("/yukle")
    def form_yukle() -> Any:
        sonuc = yukle([d for d in request.files.getlist("dosya") if d.filename])
        for s in sonuc:
            if "hata" in s:
                flash(f"{s['dosya']}: {s['hata']}", "hata")
        n = Counter(s.get("durum") for s in sonuc)
        parcalar = [f"{n[d]} {ad}" for d, ad in (
            ("otomatik", "belge sorunsuz"), ("inceleme", "belgede sorun var"),
            ("gider", "gider faturası muhasebeye gitti"), ("vardi", "dosya zaten yüklenmişti"),
            ("ekstre", "banka ekstresi işlendi")) if n[d]]
        if parcalar:
            flash(", ".join(parcalar) + ".", "iyi")
        return redirect(url_for("bugun_sayfasi"))

    @app.post("/ornek")
    def ornek() -> Any:
        ornekleri_yukle()
        return redirect(url_for("bugun_sayfasi"))

    @app.get("/ornek/SVK-5002_gumruk.pdf")
    def ornek_duzeltilmis() -> Response:
        return indir((ORNEKLER / "duzeltilmis" / "SVK-5002_gumruk.pdf").read_bytes(), "SVK-5002_gumruk_duzeltilmis.pdf")

    # --- Sayfalar ---

    def acik_isler() -> list[Is]:
        return isler(depo, defter(), kurum(), gun(), okuyucu()[1] == "Claude", tl)

    @app.get("/")
    def bugun_sayfasi() -> str:
        belgeler = depo.listele()
        return render_template("bugun.html", isler=(i := acik_isler()), toplam=len(belgeler),
                               sorunsuz=sum(b["durum"] != "inceleme" for b in belgeler),
                               ornek_ipucu=bool(vt.ayar("ornek")) and any(x.konu == "SVK-5002" for x in i),
                               tamam=[s["no"] for s in depo.sevkiyatlar() if s["no"] and not s["acik"]])

    @app.get("/sevkiyatlar")
    def sevkiyatlar() -> str:
        return render_template("sevkiyatlar.html", sevkiyatlar=depo.sevkiyatlar(), gecersiz=depo.listele(gecersiz=True))

    @app.get("/sevkiyat/<path:no>")
    def sevkiyat(no: str) -> str:
        s = depo.sevkiyat(no)
        sutunlar = {t: next((b for b in s["belgeler"] if b["belge"].tur == t), None)
                    for t in ("fatura", "irsaliye", "gumruk")}
        miktar = miktar_toplami([b["belge"] for b in s["belgeler"]])
        satirlar = [(ad, {t: goster(getattr(b["belge"], alan)) if b else None for t, b in sutunlar.items()}, alan)
                    for alan, ad in (("belge_no", "Belge no"), ("tarih", "Tarih"), ("gonderici", "Gönderici"),
                                     ("alici", "Alıcı"), ("kap_adedi", "Kap adedi"), ("brut_kg", "Brüt ağırlık, kg"))]
        satirlar.append(("Toplam mal miktarı", {t: goster(miktar.get(t)) if b else None for t, b in sutunlar.items()},
                         "miktar"))
        return render_template("sevkiyat.html", s=s, sutunlar=sutunlar, satirlar=satirlar,
                               farkli={a for x in s["sorunlar"] if x.kod == "uyusmuyor" for a in x.alanlar},
                               isler=[i for i in acik_isler() if i.konu == no])

    @app.post("/sevkiyat/<path:no>/kabul")
    def sevkiyat_kabul(no: str) -> Any:
        depo.sevkiyat_kabul(no, request.form.get("neden", ""), g.kullanici["ad"])
        flash(f"{no} kapatıldı. Belgeler değişirse yeniden karşına çıkar.", "iyi")
        return redirect(url_for("sevkiyat", no=no))

    @app.route("/belge/<int:kimlik>", methods=["GET", "POST"])
    def belge(kimlik: int) -> Any:
        b = depo.getir(kimlik)
        if request.method == "POST":
            alanlar = [*CEVIRICI, "tur"]
            kalan = depo.onayla(kimlik, {a: request.form[a] for a in alanlar if a in request.form}, g.kullanici["ad"])
            flash("Kaydedildi, ama hâlâ sorun var." if kalan else "Belge onaylandı.", "hata" if kalan else "iyi")
            return redirect(url_for("belge", kimlik=kimlik))
        isaret = {a for s in b["sorunlar"] for a in s.alanlar} if b["durum"] == "inceleme" else set()
        buna_ait = [i for i in acik_isler() if i.oncelik in (2, 4)
                    and any((k.tablo, k.id) == ("belge", kimlik) for k in i.kanitlar)]
        return render_template("belge.html", b=b, gecmis=depo.gecmis(kimlik), alanlar=CEVIRICI, isaret=isaret,
                               isler=buna_ait)

    @app.post("/belge/<int:kimlik>/<any(kabul, gecersiz, geri):islem>")
    def belge_islem(kimlik: int, islem: str) -> Any:
        if islem == "kabul":
            depo.kabul(kimlik, request.form.get("neden", ""), g.kullanici["ad"])
        else:
            depo.gecersiz(kimlik, g.kullanici["ad"], geri=islem == "geri")
        return redirect(url_for("belge", kimlik=kimlik))

    def icerik(tablo: str, kimlik: int) -> bytes:
        r = vt.db.execute(f"SELECT icerik FROM {tablo} WHERE id = ?", (kimlik,)).fetchone()
        if r is None or not r["icerik"]:
            raise KayitYok(kimlik)
        return r["icerik"]

    @lru_cache(maxsize=64)
    def resim(tablo: str, kimlik: int, sayfa: int) -> bytes:
        return sayfa_resmi(icerik(tablo, kimlik), sayfa)

    @app.get("/<any(belge, fatura):tablo>/<int:kimlik>/sayfa-<int:sayfa>.png")
    def sayfa(tablo: str, kimlik: int, sayfa: int) -> Response:
        return Response(resim(tablo, kimlik, sayfa), mimetype="image/png",
                        headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/<any(belge, fatura):tablo>/<int:kimlik>/asli.pdf")
    def pdf(tablo: str, kimlik: int) -> Response:
        return Response(icerik(tablo, kimlik), mimetype="application/pdf")

    # --- Muhasebe ---

    @app.get("/muhasebe")
    def muhasebe() -> str:
        m = defter()
        yardim = {i.git[1].get("_anchor"): i for i in acik_isler() if i.git and i.git[0] == "muhasebe"}
        return render_template("muhasebe.html", ay=gun().strftime("%m.%Y"), faturalar=m.bekleyen("fatura"),
                               hareketler=m.bekleyen("banka"), vadeler=m.vade_raporu(gun()), yardim=yardim,
                               kdv=m.kdv_ozeti(gun().strftime("%Y-%m")), mizan=[dict(r) for r in m.mizan()])

    @app.get("/muhasebe/fisler")
    def fisler() -> str:
        m = defter()
        return render_template("defter.html", fisler=[
            (f, bool(f[0]["fatura_id"]) and m.fatura(f[0]["fatura_id"])["durum"] == "kayitli") for f in m.fisler(100)])

    @app.get("/muhasebe/fisler.xlsx")
    def fis_excel() -> Response:
        kitap = Workbook()
        s = kitap.active
        s.append(["Fiş", "Tarih", "Hesap kodu", "Hesap adı", "Borç", "Alacak", "Açıklama", "Yapan"])
        for r in vt.db.execute("SELECT * FROM yevmiye ORDER BY fis, id"):
            s.append([r["fis"], date.fromisoformat(r["tarih"]), r["hesap"], HESAPLAR[r["hesap"]], r["borc"] / 100,
                      r["alacak"] / 100, r["aciklama"], r["kullanici"]])
            for h in s[s.max_row]:
                if h.data_type == "f":  # "=" ile başlayan açıklama formül olarak çalışmasın
                    h.data_type = "s"
        cikti = io.BytesIO()
        kitap.save(cikti)
        return indir(cikti.getvalue(), "fisler.xlsx")

    def indir(veri: bytes, ad: str) -> Response:
        return Response(veri, mimetype="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename={ad}"})

    @app.post("/muhasebe/fatura/<int:kimlik>/<any(kaydet, reddet, cari, iptal):islem>")
    def fatura_islem(kimlik: int, islem: str) -> Any:
        m, kim, f = defter(), g.kullanici["ad"], request.form
        if islem == "kaydet":
            fis = m.kaydet(kimlik, f.get("hesap", ""), kim)
            flash(f"Kaydedildi, fiş {fis}.", "iyi")
        elif islem == "reddet":
            m.reddet(kimlik, f.get("neden", ""), kim)
            flash("Fatura reddedildi.", "iyi")
        elif islem == "cari":
            fatura = m.fatura(kimlik)
            m.cari_ekle(fatura["vkn"], fatura["cari"], int(f.get("vade") or 30))
            flash(f"{fatura['cari']} için cari kart açıldı.", "iyi")
        else:
            m.iptal(kimlik, f.get("neden", ""), kim, gun())
            flash("Ters fiş yazıldı.", "iyi")
        return redirect(url_for("fisler" if islem == "iptal" else "muhasebe"))

    @app.post("/muhasebe/banka/<int:kimlik>/<any(eslestir, gider):islem>")
    def banka_islem(kimlik: int, islem: str) -> Any:
        if islem == "eslestir":
            faturalar = [int(x) for x in request.form.get("faturalar", "").split(",") if x.isdigit()]
            defter().banka_onayla(kimlik, faturalar, g.kullanici["ad"])
            flash("Banka hareketi faturayla eşleşti.", "iyi")
        else:
            defter().banka_gider(kimlik, "780", g.kullanici["ad"])
            flash("Banka kesintisi gidere yazıldı.", "iyi")
        return redirect(url_for("muhasebe"))

    # --- Yönetim ---

    @app.route("/yonetim", methods=["GET", "POST"])
    @yonetici_ister
    def yonetim() -> Any:
        if request.method == "POST":
            if ad := request.form.get("kurum", "").strip():
                vt.ayar_yaz("kurum", ad)
            if "anahtar" in request.form:
                vt.ayar_yaz("claude_anahtari", request.form["anahtar"].strip())
            flash("Ayarlar kaydedildi.", "iyi")
            return redirect(url_for("yonetim"))
        kullanicilar = vt.db.execute("SELECT * FROM kullanici WHERE aktif = 1 ORDER BY ad").fetchall()
        return render_template("yonetim.html", anahtar=vt.ayar("claude_anahtari"), kullanicilar=kullanicilar,
                               ortamdan=bool(os.environ.get("ANTHROPIC_API_KEY")))

    @app.get("/yedek.db")
    @yonetici_ister
    def yedek() -> Response:
        with tempfile.TemporaryDirectory() as t:
            vt.yedek(Path(t) / "yedek.db")
            return indir((Path(t) / "yedek.db").read_bytes(), f"evrak-yedek-{date.today()}.db")

    # --- API ---

    @app.post("/api/belgeler")
    def api_yukle() -> Any:
        sonuc = yukle(request.files.getlist("dosya"))
        return sonuc, 422 if not sonuc or any("hata" in s for s in sonuc) else 201

    @app.get("/api/sevkiyatlar")
    def api_sevkiyat() -> Any:
        return [{"no": s["no"], "sorunlar": [str(x) for x in s["sorunlar"]], "belgeler": [
            {"id": b["id"], "durum": b["durum"], "sorunlar": [str(x) for x in b["sorunlar"]],
             **b["belge"].model_dump(mode="json")} for b in s["belgeler"]]} for s in depo.sevkiyatlar()]

    return app, vt

