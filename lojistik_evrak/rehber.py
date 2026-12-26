"""Bulunan hatayı yapılacak işe çevirir: ne oldu, neden önemli, şimdi ne yapmalı, kime ne yazmalı.

Buradaki metinler sabittir, model yazmaz. Kullanıcı aynı hatada hep aynı yolu görür.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import quote

from .depo import Depo
from .dogrulama import AD, Sorun, miktar_toplami, vkn_son_hane
from .modeller import Belge, goster
from .muhasebe import Muhasebe, kucult

BELGE = {"fatura": "Fatura", "irsaliye": "İrsaliye", "gumruk": "Gümrük beyannamesi", "bilinmiyor": "Belge"}
BELGEDEKI = {"fatura": "faturada", "irsaliye": "irsaliyede", "gumruk": "gümrük beyannamesinde",
             "bilinmiyor": "belgede"}
DUZELT = "Göndericiden düzeltilmiş fatura iste"
OLCU = {"brut_kg": ("Ağırlık", "kg"), "kap_adedi": ("Kap sayısı", "kap"), "miktar": ("Mal miktarı", "adet")}


@dataclass(frozen=True)
class Mesaj:
    kime: str
    konu: str
    metin: str

    @property
    def mailto(self) -> str:
        return f"mailto:?subject={quote(self.konu)}&body={quote(self.metin)}"


@dataclass(frozen=True)
class Kanit:
    """Hatanın belgede göründüğü yer. `yer` yoksa yalnızca değer gösterilir."""

    tablo: str  # belge | fatura
    id: int
    tur: str
    ad: str
    deger: str
    yer: dict[str, Any] | None = None


@dataclass(frozen=True)
class Is:
    oncelik: int  # küçük olan üstte
    konu: str  # sevkiyat no ya da firma
    baslik: str
    yap: str  # kapalı satırda görünen tek cümlelik cevap
    neden: str
    adimlar: list[str]
    kanitlar: list[Kanit] = field(default_factory=list)
    mesaj: Mesaj | None = None
    git: tuple[str, dict[str, Any]] | None = None  # (sayfa, parametreler)
    buton: str = ""


def _mesaj(kime: str, konu: str, govde: str, kurum: str) -> Mesaj:
    return Mesaj(kime, konu, f"Merhaba,\n\n{govde}\n\nTeşekkürler,\n{kurum}")


def _cumle(s: str) -> str:
    """“A.Ş.” ile biten metne ikinci nokta konmasın."""
    return s if s.endswith(".") else s + "."


def _buyuk(s: str) -> str:
    return ("İ" if s[0] == "i" else s[0].upper()) + s[1:]


def _kanit(b: dict[str, Any], alan: str, tablo: str = "belge") -> Kanit:
    if tablo == "fatura":
        deger = {"belge_no": b["no"], "alici": "", "gonderici": b["cari"]}.get(alan, "")
        return Kanit(tablo, b["id"], "fatura", AD.get(alan, ""), deger, b["yerler"].get(alan))
    belge: Belge = b["belge"]
    deger = "" if alan == "kalemler" else goster(getattr(belge, alan))
    return Kanit(tablo, b["id"], belge.tur, AD.get(alan, "Kalemler"), deger, b["yerler"].get(alan))


def belge_isi(b: dict[str, Any], s: Sorun, kurum: str) -> Is:
    belge: Belge = b["belge"]
    no, konu = belge.belge_no or b["dosya"], belge.sevkiyat_no or b["dosya"]
    ortak = {"konu": konu, "kanitlar": [_kanit(b, s.alanlar[0])], "git": ("belge", {"kimlik": b["id"]}),
             "buton": "Belgeyi aç"}
    iste = [f"Belgeye bak. {{}} Program yanlış okuduysa {BELGEDEKI[belge.tur]} yazanı gir ve onayla.",
            "Belgede de böyle yazıyorsa göndericiden düzeltilmişini iste. Mesaj hazır.",
            "Yeni PDF gelince ana sayfaya bırak. Eskisinin yerine kendisi geçer."]
    if s.kod == "vkn":
        vkn = belge.gonderici_vkn or ""
        dogru = vkn_son_hane(vkn)
        neden = (f"Son hane ilk dokuz haneden hesaplanır. {dogru} olmalıydı, {vkn[-1]} yazıyor. "
                 "Demek ki hanelerden biri yanlış." if dogru is not None else
                 f"Vergi numarası 10 hanelidir, burada {len(vkn)} hane var.")
        return Is(2, baslik="Faturadaki vergi numarası yanlış", yap=DUZELT, neden=neden,
                  adimlar=[iste[0].format(f"{vkn} mi yazıyor?"), *iste[1:]], **ortak,
                  mesaj=_mesaj(belge.gonderici or "Gönderici", f"{no} numaralı faturada düzeltme", (
                      f"{konu} sevkiyatının {no} numaralı faturasını işlerken vergi numaranızın hatalı yazıldığını "
                      f"gördük. Faturada {vkn} yazıyor ama bu numara geçerli bir vergi numarası değil.\n\n"
                      "Sevkiyat beklemesin diye düzeltilmiş faturayı bugün gönderebilir misiniz?"), kurum))
    return Is(2, baslik="Faturadaki hesap tutmuyor", yap=DUZELT, neden=_cumle(s.mesaj),
              adimlar=[iste[0].format("Rakamlar aynı mı?"), *iste[1:]], **ortak,
              mesaj=_mesaj(belge.gonderici or "Gönderici", f"{no} numaralı faturada düzeltme", (
                  f"{konu} sevkiyatının {no} numaralı faturasında tutarlar birbirini tutmuyor: {_cumle(s.mesaj)}\n\n"
                  "Ödeme gecikmesin diye düzeltilmiş faturayı bugün gönderebilir misiniz?"), kurum))


def sevkiyat_isi(sev: dict[str, Any], s: Sorun, kurum: str) -> Is:
    no, belgeler, alan = sev["no"], sev["belgeler"], s.alanlar[0]
    ortak = {"konu": no, "git": ("sevkiyat", {"no": no}), "buton": "Belgeleri karşılaştır"}
    gonderici = next((b["belge"].gonderici for b in belgeler if b["belge"].gonderici), None) or "Gönderici"
    if s.kod == "uyusmuyor":
        ad, birim = OLCU[alan]
        if alan == "miktar":
            degerler = miktar_toplami([b["belge"] for b in belgeler])
            kanitlar = [_kanit(b, "kalemler") for b in belgeler]
        else:
            degerler = {b["belge"].tur: d for b in belgeler if (d := getattr(b["belge"], alan)) is not None}
            kanitlar = [_kanit(b, alan) for b in belgeler if b["belge"].tur in degerler]
        fark = max(degerler.values()) - min(degerler.values())
        yazan = ", ".join(f"{BELGEDEKI[t]} {goster(d)}" for t, d in sorted(degerler.items(), reverse=True))
        bak = {"brut_kg": "kantar fişine ya da çeki listesine", "kap_adedi": "çeki listesine",
               "miktar": "sipariş ya da çeki listesine"}[alan]
        return Is(1, baslik=f"{ad} belgelerde {goster(fark.normalize())} {birim} farklı",
                  yap="Doğrusunu bul, yanlış belgeyi düzelttir",
                  neden=f"{_buyuk(yazan)} yazıyor. "
                        "Fark düzelmeden araç yola çıkarsa gümrükte takılabilir.",
                  adimlar=[f"Doğru sayıyı bul: {bak} bak.",
                           "Yanlış olan gümrük beyannamesiyse gümrük müşavirine, irsaliyeyse göndericiye yaz. "
                           "Mesaj hazır.",
                           "Düzeltilmiş PDF gelince ana sayfaya bırak. Eskisinin yerine kendisi geçer."],
                  kanitlar=kanitlar, **ortak,
                  mesaj=_mesaj(f"{gonderici} ya da gümrük müşaviri", f"{no} sevkiyatında {kucult(ad)} farkı", (
                      f"{no} sevkiyatının belgelerinde {kucult(ad)} birbirini tutmuyor: {yazan} yazıyor.\n\n"
                      "Araç gümrükte beklemesin diye doğru değeri teyit edip hatalı belgenin düzeltilmişini bugün "
                      "gönderebilir misiniz?"), kurum))
    if s.kod == "eksik":
        ad = BELGE[alan]
        kime = "Gümrük müşaviri" if alan == "gumruk" else gonderici
        return Is(3, baslik=f"{ad} henüz gelmedi", yap=f"{kime} göndersin",
                  neden="Üç belge tamamlanmadan karşılaştırma yapılamaz.",
                  adimlar=[f"Göndermesi gereken: {kime.rstrip('.')}. Mesaj hazır.", "Gelince PDF'i ana sayfaya bırak."],
                  kanitlar=[], **ortak,
                  mesaj=_mesaj(kime, f"{no} sevkiyatı için {kucult(ad)}", (
                      f"{no} sevkiyatının evrakını tamamlıyoruz, yalnızca {kucult(ad)} eksik.\n\n"
                      "Araç planlandığı gibi çıkabilsin diye bugün gönderebilir misiniz?"), kurum))
    ayni = [b for b in belgeler if b["belge"].tur == alan]
    return Is(3, baslik=f"Aynı sevkiyatta {len(ayni)} {kucult(BELGE[alan])} var", yap="Geçerli olanı seç",
              neden="Hangisinin geçerli olduğuna program karar veremez.",
              adimlar=["İkisini de aç, geçerli olanı bul.", "Diğerinin sayfasında “Geçersiz say” düğmesine bas."],
              kanitlar=[_kanit(b, "belge_no") for b in ayni], **ortak)


def okunamayan_isi(belgeler: list[dict[str, Any]], claude: bool) -> Is:
    b = belgeler[0]
    adet = f"{len(belgeler)} belge" if len(belgeler) > 1 else "Bir belge"
    adimlar = ["Belgeyi aç. Sayfa solda durur, boş kutuları ona bakarak doldur ve onayla."]
    if not claude:
        adimlar.append("Bunu her seferinde yapmamak için Yönetim sayfasından Claude anahtarı gir. "
                       "Claude görmediği düzendeki belgeyi de okur.")
    return Is(4, konu=b["belge"].sevkiyat_no or "Sevkiyatı belli değil", baslik=f"{adet} okunamadı",
              yap="Belgeye bakıp boş kutuları doldur",
              neden="Bu firmanın belge düzenini program tanımıyor. Tahmin etmek yerine sana soruyor.",
              adimlar=adimlar, kanitlar=[Kanit("belge", x["id"], x["belge"].tur, "", x["dosya"]) for x in belgeler],
              git=("belge", {"kimlik": b["id"]}), buton="İlk belgeyi aç")


def fatura_isi(f: dict[str, Any], s: Sorun, kurum: str) -> Is:
    no, cari, alan = f["no"], f["cari"], s.alanlar[0] if s.alanlar else "belge_no"
    git = ("muhasebe", {"_anchor": f"fatura-{f['id']}"})
    kanit = [_kanit(f, alan, "fatura")] if f["yerler"].get(alan) else []
    if s.kod == "mukerrer":
        return Is(5, cari, "Bu fatura ikinci kez gelmiş", "Aynıysa reddet",
                  f"{no} numaralı fatura zaten kayıtlı. Yeniden girilirse iki kez ödenir.",
                  ["Aynı fatura mı diye bak.", "Aynıysa Reddet düğmesine bas."], kanit, None, git,
                  "Faturaya git")
    if s.kod == "cari_yok":
        return Is(6, cari, "Yeni bir firmadan fatura geldi", "Cari kart aç",
                  "Bu firmanın cari kartı yok, o yüzden kaydedilemiyor.",
                  ["Firmayı tanıyor musun? Tanıyorsan “Cari kart aç” düğmesine bas.",
                   "Tanımıyorsan önce satın alan kişiye sor."], kanit, None, git, "Faturaya git")
    baslik, neden = {
        "baska_firma": ("Fatura bize kesilmemiş", f"{_cumle(s.mesaj)} Bizim deftere yazılamaz."),
        "kdv_orani": ("Faturadaki KDV oranı yanlış", f"{_cumle(s.mesaj)} Geçerli oranlar %1, %10 ve %20."),
        "vkn": ("Faturadaki vergi numarası yanlış", _cumle(s.mesaj)),
        "toplam": ("Faturadaki hesap tutmuyor", _cumle(s.mesaj)),
        "doviz": ("Dövizli fatura geldi", f"{_cumle(s.mesaj)} Program döviz kuru hesaplamaz."),
    }.get(s.kod, ("Fatura okunamadı", _cumle(s.mesaj)))
    if s.kod in ("doviz", "okunamadi", "tur"):
        return Is(6, cari or f["no"] or "Fatura", baslik, "Elle gir", neden,
                  ["Bu faturayı muhasebe programına elle gir.", "Burada Reddet düğmesine bas, nedenini yaz."], kanit,
                  None, git, "Faturaya git")
    return Is(5, cari, baslik, DUZELT, neden,
              [f"{cari} firmasından düzeltilmiş fatura iste. Mesaj hazır.",
               "Reddet düğmesine bas. Yeni fatura gelince PDF'i ana sayfaya bırak."], kanit,
              _mesaj(cari, f"{no} numaralı faturada düzeltme", (
                  f"{no} numaralı faturanızı kaydedemedik. Nedeni: {_cumle(s.mesaj)}\n\n"
                  "Ödemeniz gecikmesin diye düzeltilmiş faturayı gönderebilir misiniz?"), kurum),
              git, "Faturaya git")


def muhasebe_isleri(m: Muhasebe, kurum: str, bugun: date, tl: Any) -> Iterable[Is]:
    faturalar = m.bekleyen("fatura")
    for f in faturalar:
        if f["sorunlar"]:
            yield fatura_isi(f, f["sorunlar"][0], kurum)
    for v in m.vade_raporu(bugun):
        gun, vade = v["gecikme"], date.fromisoformat(v["vade"]).strftime("%d.%m.%Y")
        if v["yon"] == "giden" and gun > 30:
            yield Is(6, v["cari"], f"{gun} gündür ödeme yapılmadı", "Hatırlatma gönder",
                     f"{v['no']} numaralı faturadan {tl(v['kalan'])} TL alacak var. Vadesi {vade} tarihinde doldu.",
                     ["Banka hareketlerinde bekleyen bir ödeme var mı bak.", "Yoksa hatırlatma gönder. Mesaj hazır."],
                     [], _mesaj(v["cari"], f"{v['no']} numaralı faturanın ödemesi", (
                         f"{vade} vadeli {v['no']} numaralı faturamızdan {tl(v['kalan'])} TL henüz hesabımıza geçmedi. "
                         "Gözden kaçmış olabilir diye hatırlatmak istedik.\n\nÖdeme yapıldıysa dekontu, yapılmadıysa "
                         "planladığınız tarihi paylaşabilir misiniz?"), kurum),
                     ("muhasebe", {"_anchor": "vade"}), "Muhasebeyi aç")
    if hazir := sum(not f["sorunlar"] for f in faturalar):
        yield Is(7, "Muhasebe", f"{hazir} fatura kayda hazır", "Hesap kodlarını onayla",
                 "Kontrolleri geçti. Hesap kodunu görüp onaylaman yeterli.",
                 ["Önerilen hesap kodu doğruysa Kaydet düğmesine bas."], [], None, ("muhasebe", {}), "Muhasebeyi aç")
    if banka := len(m.bekleyen("banka")):
        yield Is(7, "Muhasebe", f"{banka} banka hareketi karar bekliyor", "Önerileri kontrol et",
                 "Program hangi faturaya ait olduğundan emin olamadı, önerisini ve nedenini yazdı.",
                 ["Öneri doğruysa Eşleştir düğmesine bas."], [], None, ("muhasebe", {"_anchor": "banka"}),
                 "Muhasebeyi aç")


def isler(depo: Depo, m: Muhasebe, kurum: str, bugun: date, claude: bool, tl: Any) -> list[Is]:
    """Bütün açık işler, en acil olan üstte."""
    sonuc, okunamayan = [], []
    for sev in depo.sevkiyatlar():
        if sev["no"] and not sev["karar"]:
            sonuc += [sevkiyat_isi(sev, s, kurum) for s in sev["sorunlar"]]
        for b in sev["belgeler"]:
            if b["durum"] != "inceleme":
                continue
            if any(s.kod in ("okunamadi", "tur") for s in b["sorunlar"]):
                okunamayan.append(b)
            else:
                sonuc += [belge_isi(b, s, kurum) for s in b["sorunlar"]]
    if okunamayan:
        sonuc.append(okunamayan_isi(okunamayan, claude))
    sonuc += muhasebe_isleri(m, kurum, bugun, tl)
    return sorted(sonuc, key=lambda i: i.oncelik)

