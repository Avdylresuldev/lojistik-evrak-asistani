"""Web arayüzü ve JSON API."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit

from flask import Flask, Response, abort, redirect, render_template, request, url_for

from .cikarim import CikarimHatasi, varsayilan_cikarici
from .depo import Depo
from .dogrulama import AD
from .modeller import CEVIRICI, goster

ALAN_ADI = AD | {"gonderici": "Gönderici", "alici": "Alıcı", "kalemler": "Kalemler (tanım; miktar; fiyat; tutar)"}
TUR_ADI = {"fatura": "Fatura", "irsaliye": "İrsaliye", "gumruk": "Gümrük beyannamesi", "bilinmiyor": "Bilinmiyor"}
DURUM_ADI = {"otomatik": "Otomatik geçti", "inceleme": "İnceleme bekliyor", "onaylandi": "Onaylandı"}


def uygulama(depo: Depo | None = None, cikarici: Any = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
    depo = depo or Depo(os.environ.get("EVRAK_DB", "evrak.db"))
    cikarici, cikarici_adi = (cikarici, "özel") if cikarici else varsayilan_cikarici()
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

    return app
