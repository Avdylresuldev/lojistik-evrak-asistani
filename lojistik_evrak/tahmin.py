"""Varış süresi (ETA) tahmini: python -m lojistik_evrak.tahmin

Veri simülasyondur, bu yüzden sonuçlar gerçek filoyu temsil etmez. Amaç yöntemi
göstermek: zamana göre bölme, basit yönteme karşı kıyas ve "en geç" tahmini.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

HATLAR = {"İstanbul-Ankara": (450, 0), "İzmir-Mersin": (900, 0), "İstanbul-Sofya": (550, 1),
          "Bursa-Münih": (2000, 1), "Mersin-Van": (1050, 0)}
OZELLIKLER = ["mesafe_km", "yuk_kg", "gun", "cikis_saati", "sinir"]


def veri_uret(adet: int = 6000, tohum: int = 3) -> pd.DataFrame:
    r = np.random.default_rng(tohum)
    hat = r.choice(list(HATLAR), adet)
    km = np.array([HATLAR[h][0] for h in hat])
    sinir = np.array([HATLAR[h][1] for h in hat])
    gun, saat, yuk = r.integers(0, 7, adet), r.integers(0, 24, adet), r.uniform(500, 24000, adet)
    surus = km / (68 - yuk / 3000)
    dinlenme = np.floor(surus / 9) * 11
    # Sınır kuyruğu hafta sonuna doğru uzar; dağılımın kuyruğu kalındır.
    kuyruk = sinir * r.lognormal(1.2 + 0.25 * (gun >= 4), 0.6, adet)
    trafik = 1.5 * np.isin(saat, [7, 8, 17, 18])
    sure = (surus + dinlenme + kuyruk + trafik) * r.normal(1, 0.05, adet)
    return pd.DataFrame({"hat": hat, "mesafe_km": km, "yuk_kg": yuk, "gun": gun, "cikis_saati": saat,
                         "sinir": sinir, "sure_saat": sure})


def olc(veri: pd.DataFrame) -> dict[str, float]:
    # Satırlar zaman sıralı kabul edilir: geçmişle eğit, sonraki dönemde sına.
    kes = int(len(veri) * 0.8)
    egitim, sinama = veri[:kes], veri[kes:]
    y = sinama["sure_saat"]
    ortalama = sinama["hat"].map(egitim.groupby("hat")["sure_saat"].mean())
    orta = HistGradientBoostingRegressor(loss="absolute_error", random_state=0)
    gec = HistGradientBoostingRegressor(loss="quantile", quantile=0.9, random_state=0)
    orta.fit(egitim[OZELLIKLER], egitim["sure_saat"])
    gec.fit(egitim[OZELLIKLER], egitim["sure_saat"])
    return {
        "hat_ortalamasi_mae": float((ortalama - y).abs().mean()),
        "model_mae": float(np.abs(orta.predict(sinama[OZELLIKLER]) - y).mean()),
        "en_gec_kapsama": float((y <= gec.predict(sinama[OZELLIKLER])).mean()),
    }


if __name__ == "__main__":
    s = olc(veri_uret())
    print(f"Hat ortalaması ile hata : {s['hat_ortalamasi_mae']:.2f} saat")
    print(f"Model ile hata          : {s['model_mae']:.2f} saat")
    print(f"'En geç' tahmini içinde kalan sefer: {s['en_gec_kapsama']:.1%} (hedef %90)")
