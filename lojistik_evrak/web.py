"""Web arayüzü ve JSON API."""

from __future__ import annotations

import os
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from flask import Flask, Response, abort, redirect, render_template, request, url_for

from .cikarim import CikarimHatasi, varsayilan_cikarici
from .depo import Depo
from .dogrulama import AD
from .modeller import CEVIRICI, goster
from .muhasebe import CARI_YOK, GIDER_HESAPLARI, GUVEN_ESIGI, HESAPLAR, Muhasebe, MuhasebeHatasi, pdf_al

ALAN_ADI = AD | {"gonderici": "Gönderici", "alici": "Alıcı", "kalemler": "Kalemler (tanım; miktar; fiyat; tutar)"}
TUR_ADI = {"fatura": "Fatura", "irsaliye": "İrsaliye", "gumruk": "Gümrük beyannamesi", "bilinmiyor": "Bilinmiyor"}
DURUM_ADI = {"otomatik": "Otomatik geçti", "inceleme": "İnceleme bekliyor", "onaylandi": "Onaylandı"}


def tl(kurus: int) -> str:
    return f"{kurus / 100:,.2f}".translate(str.maketrans(",.", ".,"))


def uygulama(depo: Depo | None = None, cikarici: Any = None, muhasebe_defteri: Muhasebe | None = None,
             bugun: date | None = None) -> Flask:
    """bugun: yalnızca demo ve testte verilir, yoksa gerçek tarih kullanılır."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
    depo = depo or Depo(os.environ.get("EVRAK_DB", "evrak.db"))
    cikarici, cikarici_adi = (cikarici, "özel") if cikarici else varsayilan_cikarici()
    m = muhasebe_defteri or Muhasebe(depo.db)
    app.jinja_env.globals.update(tl=tl, HESAP=HESAPLAR, gider=GIDER_HESAPLARI, esik=GUVEN_ESIGI, cari_yok=CARI_YOK)
    app.jinja_env.filters["fatura_no"] = lambda i: m.fatura(i)["no"]
    app.jinja_env.globals.update(goster=goster, TUR=TUR_ADI, DURUM=DURUM_ADI, ALAN=ALAN_ADI, cikarici=cikarici_adi)

    @app.before_request
    def ayni_kaynak() -> None:
        """Başka bir sitenin formu bu sunucuya istek göndermesin."""
        kaynak = request.headers.get("Origin")
        if request.method == "POST" and kaynak and urlsplit(kaynak).netloc != request.host:
            abort(403)

    def yukle(dosyalar: list[Any]) -> list[dict[str, Any]]:
        sonuc = []
        for d in dosyalar:
            try:
                kimlik, yeni = depo.isle(d.filename or "adsız.pdf", d.read(), cikarici)
                sonuc.append({"dosya": d.filename, "id": kimlik, "yeni": yeni, "durum": depo.getir(kimlik)["durum"]})
            except CikarimHatasi as e:
                sonuc.append({"dosya": d.filename, "hata": str(e)})
        return sonuc

    @app.get("/")
    def liste() -> str:
        belgeler = depo.listele()
        sayac = {d: sum(b["durum"] == d for b in belgeler) for d in DURUM_ADI}
        return render_template("liste.html", sevkiyatlar=depo.sevkiyatlar(), sayac=sayac, toplam=len(belgeler))

    @app.post("/yukle")
    def form_yukle() -> Any:
        hatalar = [s for s in yukle(request.files.getlist("dosya")) if "hata" in s]
        if hatalar:
            return render_template("hata.html", hatalar=hatalar), 422
        return redirect(url_for("liste"))

    @app.route("/belge/<int:kimlik>", methods=["GET", "POST"])
    def belge(kimlik: int) -> Any:
        try:
            if request.method == "POST":
                depo.onayla(kimlik, {a: request.form[a] for a in CEVIRICI if a in request.form})
                return redirect(url_for("belge", kimlik=kimlik))
            return render_template("belge.html", b=depo.getir(kimlik), gecmis=depo.gecmis(kimlik), alanlar=CEVIRICI)
        except KeyError:
            abort(404)

    @app.get("/belge/<int:kimlik>/pdf")
    def pdf(kimlik: int) -> Response:
        try:
            return Response(depo.getir(kimlik)["icerik"], mimetype="application/pdf")
        except KeyError:
            abort(404)

    @app.post("/api/belgeler")
    def api_yukle() -> Any:
        sonuc = yukle(request.files.getlist("dosya"))
        return sonuc, 422 if not sonuc or any("hata" in s for s in sonuc) else 201

    @app.get("/api/sevkiyatlar")
    def api_sevkiyat() -> Any:
        return [{"no": s["no"], "sorunlar": s["sorunlar"], "belgeler": [
            {"id": b["id"], "durum": b["durum"], "sorunlar": b["sorunlar"], **b["belge"].model_dump(mode="json")}
            for b in s["belgeler"]]} for s in depo.sevkiyatlar()]

    @app.get("/muhasebe")
    def muhasebe() -> str:
        gun = bugun or date.today()
        return render_template("muhasebe.html", bugun=gun, ay=gun.strftime("%m.%Y"), faturalar=m.bekleyen("fatura"),
                               hareketler=m.bekleyen("banka"), vadeler=m.vade_raporu(gun),
                               kdv=m.kdv_ozeti(gun.strftime("%Y-%m")), mizan=[dict(r) for r in m.mizan()])

    @app.get("/muhasebe/defter")
    def defter() -> str:
        return render_template("defter.html", fisler=[
            (f, bool(f[0]["fatura_id"]) and m.fatura(f[0]["fatura_id"])["durum"] == "kayitli") for f in m.fisler()])

    @app.post("/muhasebe/fatura/<int:kimlik>/iptal")
    def fatura_iptal(kimlik: int) -> Any:
        m.iptal(kimlik, request.form.get("neden", ""), kisi(), bugun or date.today())
        return redirect(url_for("defter"))

    @app.post("/muhasebe/yukle")
    def muhasebe_yukle() -> Any:
        hatalar = []
        for d in request.files.getlist("dosya"):
            try:
                if (d.filename or "").lower().endswith(".csv"):
                    m.banka_al(d.read().decode("utf-8-sig"))
                    m.banka_eslestir()
                else:
                    pdf_al(m, d.read(), cikarici)
            except (CikarimHatasi, MuhasebeHatasi, UnicodeDecodeError) as e:
                hatalar.append({"dosya": d.filename, "hata": str(e)})
        return (render_template("hata.html", hatalar=hatalar, geri="muhasebe"), 422) if hatalar else redirect(
            url_for("muhasebe"))

    @app.errorhandler(MuhasebeHatasi)
    def muhasebe_hatasi(e: MuhasebeHatasi) -> Any:
        return render_template("hata.html", baslik="İşlem yapılmadı", geri="muhasebe", hatalar=[{"hata": str(e)}]), 422

    def kisi() -> str:
        return request.form.get("kullanici", "")

    @app.post("/muhasebe/fatura/<int:kimlik>/kaydet")
    def fatura_kaydet(kimlik: int) -> Any:
        m.kaydet(kimlik, request.form.get(f"hesap_{kimlik}", ""), kisi())
        return redirect(url_for("muhasebe"))

    @app.post("/muhasebe/fatura/<int:kimlik>/reddet")
    def fatura_reddet(kimlik: int) -> Any:
        m.reddet(kimlik, request.form.get(f"neden_{kimlik}", ""), kisi())
        return redirect(url_for("muhasebe"))

    @app.post("/muhasebe/fatura/<int:kimlik>/cari")
    def cari_ac(kimlik: int) -> Any:
        f = m.fatura(kimlik)
        m.cari_ekle(f["vkn"], f["cari"])
        return redirect(url_for("muhasebe"))

    @app.post("/muhasebe/banka/<int:kimlik>/eslestir")
    def banka_onay(kimlik: int) -> Any:
        m.banka_onayla(kimlik, [int(x) for x in request.form.get(f"fatura_{kimlik}", "").split(",") if x], kisi())
        return redirect(url_for("muhasebe"))

    @app.post("/muhasebe/banka/<int:kimlik>/gider")
    def banka_gider(kimlik: int) -> Any:
        m.banka_gider(kimlik, "780", kisi())
        return redirect(url_for("muhasebe"))

    return app
