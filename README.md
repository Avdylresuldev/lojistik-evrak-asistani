# Evrak Asistanı

[![Evrak Asistanı tanıtım videosu, izlemek için tıkla](docs/tanitim.gif)](https://github.com/Avdylresuldev/lojistik-evrak-asistani/raw/main/docs/tanitim.mp4)

**[Tanıtım videosunu izle](https://github.com/Avdylresuldev/lojistik-evrak-asistani/raw/main/docs/tanitim.mp4)** (3 dakika, Türkçe, sesli). Ses bilgisayarla üretildi, videodaki firmalar ve belgeler uydurma.

Lojistik firmasına gelen fatura, irsaliye ve gümrük beyannamesini okur, birbiriyle karşılaştırır. **Hatayı belgenin üstünde gösterir, ne yapman gerektiğini ve kime ne yazacağını söyler.** Gider faturalarını ve banka ekstresini de muhasebeye hazırlar.

*Reads invoices, waybills and customs forms, compares them, marks the mistake on the document itself and tells the user what to do next, with a ready-to-send message. Runs on your own computer.*

![Ana sayfa](docs/bugun.png)

## Hemen dene

**Windows, hiçbir şey kurmadan:**

1. [EvrakAsistani.exe dosyasını indir](https://github.com/Avdylresuldev/lojistik-evrak-asistani/releases/latest/download/EvrakAsistani.exe).
2. Çift tıkla. Windows uyarı verirse **Ek bilgi**, sonra **Yine de çalıştır** de. Uyarı, dosyanın ücretli bir imzası olmadığı için çıkar.
3. Siyah pencerede **1** yazıp Enter'a bas. Tarayıcı kendiliğinden açılır.

**Mac ve Linux** (Python 3.11 ya da yenisi gerekir):

```bash
git clone https://github.com/Avdylresuldev/lojistik-evrak-asistani
cd lojistik-evrak-asistani
./baslat.sh --demo
```

Windows'ta kaynak koddan çalıştırmak istersen `baslat.bat` dosyasına çift tıkla.

## İki dakikalık örnek

1. Ana sayfada en üstteki işe bak: **Ağırlık belgelerde 50 kg farklı.** İrsaliye 21.711,94, gümrük beyannamesi 21.761,94 diyor. İkisi de kırmızı kalemle işaretli.
2. **Hazır mesajı gör** yazısına tıkla. Göndericiye ya da gümrük müşavirine gidecek mesaj yazılmış.
3. Sarı şeritteki bağlantıdan düzeltilmiş beyannameyi indir ve sağ üstteki kutuya bırak. İş listeden kendiliğinden düşer.
4. **SVK-5001** işini aç, **Belgeyi aç** de. Faturadaki yanlış vergi numarası işaretli, doğru son hanenin kaç olması gerektiği yazıyor.
5. **Muhasebe** sayfasına geç. Aynı fatura ikinci kez gelmiş, program durdurmuş.

| Üç belge yan yana | Hata belgenin üstünde |
| --- | --- |
| ![Sevkiyat](docs/sevkiyat.png) | ![Belge](docs/belge.png) |

## Kendi firmanda kullan

1. Programı aç, **2** yaz. Firma adını, kullanıcı adını ve parolanı gir.
2. **Yönetim** sayfasından Claude API anahtarını gir. Anahtarsız program yalnızca örnek belgelerin düzenini okur; başka düzendeki belgede kutuları elle doldurman gerekir.
3. PDF'leri ve banka ekstresini (Excel ya da CSV) ana sayfadaki kutuya bırak. Hangi belgenin nereye ait olduğunu program ayırır.
4. Ekip arkadaşlarına **Yönetim** sayfasından hesap aç.

**Ofisteki herkes için** bir sunucuya Docker ile kurulur:

```bash
docker compose up -d
docker compose logs      # ilk kurulum adresi ve kodu burada yazar
```

Program yalnızca o makineden açılır. Ağa açarken önüne https sağlayan nginx ya da Caddy koy, ayarları `.env.example` dosyasında. Parolanı unutursan: `python -m lojistik_evrak parola KULLANICI`.

## Güvenlik ve KVKK

- **Veri sende kalır.** Belgeler ve kayıtlar senin bilgisayarında durur. Anahtar girmezsen hiçbir şey dışarı çıkmaz.
- **Gönderilmeden önce maskelenir.** Claude anahtarı girersen belgenin yazısı okunmak üzere Anthropic'e gider. T.C. kimlik no, telefon, IBAN, e-posta, kart ve plaka önce gizlenir, cevap gelince yerine konur.
- **Maskelenmeyenler.** Kişi adları ve adresler gizlenmez. Taranmış belge resim olarak gittiği için içindeki hiçbir şey gizlenemez.
- **Herkes kendi hesabıyla girer.** Parolalar şifrelenmiş durur. Belgeyi kimin düzelttiği ve onayladığı kayıtlıdır.
- **Son karar insanda.** Program önerir, kaydı çalışan onaylar.

Bu önlemler KVKK için işe yarar ama tek başına yetmez: aydınlatma metni, veri işleme sözleşmesi ve yurt dışına aktarım şartları firmanın sorumluluğundadır. Bir hukukçuya danış.

## Neleri yakalar

| Hata | Söylediği |
| --- | --- |
| Ağırlık, kap ya da miktar belgelerde farklı | Hangi belgede ne yazdığı, doğrusunu nereden bulacağın, hazır mesaj |
| Vergi numarası geçersiz | Doğru son hane, göndericiye hazır mesaj |
| Toplamlar tutmuyor | Olması gereken tutar |
| Belge eksik ya da iki tane | Kimden isteyeceğin, hangisini seçeceğin |
| Fatura ikinci kez gelmiş, bize kesilmemiş, KDV oranı yanlış | Kaydı durdurur, nedenini yazar |
| Müşteri ödemedi | Kaç gün geciktiği, hatırlatma mesajı |
| Belge okunamadı | Tahmin etmez, sana sorar |

## Nasıl çalışır

```mermaid
flowchart LR
  A[PDF] --> B[Claude ya da kurallar<br>alanları okur]
  B --> C{Kod kontrol eder}
  C -- temiz --> D[Kendiliğinden geçer]
  C -- sorunlu --> E[Claude bir kez<br>daha okur]
  E --> C
  C -- hâlâ sorunlu --> F[İşaretlenir, ne<br>yapılacağı söylenir]
  F --> G[İnsan karar verir]
```

| Dosya | Görevi |
| --- | --- |
| `cikarim.py` | PDF'ten alanları okur: kurallar ya da Claude |
| `dogrulama.py` | Vergi no sağlaması, toplamlar, belgeler arası karşılaştırma |
| `yer.py` | Değerin PDF'teki yerini bulur, sayfayı resme çevirir |
| `rehber.py` | Her hatayı yapılacak işe ve hazır mesaja çevirir |
| `muhasebe.py`, `ekstre.py` | Fiş, banka eşleştirme, vade, KDV |
| `depo.py`, `vt.py` | Kayıtlar, düzeltmeler, geçmiş |
| `hesap.py`, `calistir.py` | Kurulum, giriş, başlatma |

**Kararlar ve nedenleri**

- **Model sadece okur, hesap yapmaz.** Sayılar belgede yazdığı gibi alınır, çevirmeyi ve toplamayı kod yapar.
- **Yol gösteren metni model yazmaz.** Aynı hatada herkes aynı adımları görür, uydurma tavsiye çıkmaz.
- **Belgenin içindeki yazı emir sayılmaz.** Onayı model değil, kontroller ve insan verir.
- **Kayıt silinmez.** Yanlış fiş ters fişle düzeltilir, bunu veritabanı kuralı zorunlu kılar.
- **İlk hesabı ancak kurulum kodunu bilen açar.** Kod, programın açıldığı pencerede yazar.

## Ölçüm

`python degerlendir.py` 180 yapay belge, `python degerlendir_muhasebe.py` 752 yapay banka hareketi üretip ölçer.

| | Sonuç |
| --- | --- |
| Tanıdığı düzende doğru okunan alan | %100 |
| Tanımadığı düzende doğru okunan alan (Claude'suz) | %0, hepsi insana sorulur |
| Bilerek bozulan sevkiyatı yakalama | 13/13, boş alarm 0/32 |
| İnsana sorulmadan geçen belge | 126/180, bunlarda yanlış okunan 0 |
| Otomatik eşleşen banka hareketi | 463/752, bunlarda yanlış 0 |

Bankada ilk ölçümde 448 eşleşmenin 11'i yanlıştı: avans ödemesi aynı tutardaki faturaya yazılıyordu. Artık açıklamada avans, iade ya da teminat geçiyorsa karar insana kalıyor.

Her değişiklikte GitHub programı temiz bir Windows, Mac, Linux ve Docker ortamına kurar, belge bırakır ve hatayı bulup bulmadığına bakar (`tests/kurulum_dene.py`).

## Sınırlar

- Örnek belgeler ve firmalar uydurma. Gerçek belgelerdeki başarısı ölçülmedi.
- Claude ile okuma yolu sahte cevaplarla test edildi, gerçek modelle ölçülmedi. `python degerlendir.py --claude` bunu yapar.
- Muhasebe bölümü ön muhasebe içindir, resmî defter ya da beyanname yerine geçmez. Tevkifatlı ve dövizli fatura, stok ve bordro yok. Hesap seçimleri bir mali müşavire onaylatılmalı.
- e-Fatura XML dosyası okunmaz, PDF'i gerekir. Logo, Netsis gibi programlara bağlı değil; fişler Excel olarak indirilir.

## Geliştirme

```bash
pip install -r requirements-gelistirme.txt
pytest
```

`lojistik_evrak/tahmin.py` ayrı bir denemedir: varış süresi tahmininde hatayı simülasyon verisinde 2,16 saatten 1,71 saate indiriyor. Programda kullanılmaz.

Yazı tipi: Fira Sans (SIL Open Font License).
