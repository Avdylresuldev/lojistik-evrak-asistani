# Lojistik Evrak Asistanı

Bir lojistik firmasında evrak ve ön muhasebe işini hafifletir. Fatura, irsaliye ve gümrük belgelerini PDF'den okur, içindeki matematiği kontrol eder ve aynı sevkiyatın belgelerini birbiriyle karşılaştırır. Şüpheli belge insana gider, temiz belge kendiliğinden geçer. Gider faturaları için hesap önerir, banka ekstresini faturalarla eşleştirir, vade ve KDV özetini çıkarır.

*Reads invoices, waybills and customs forms from PDF, validates the numbers, cross-checks documents of the same shipment, and sends only doubtful ones to a person. Also covers pre-accounting: account suggestions, bank matching, due dates and VAT summary.*

![Sevkiyat listesi](docs/liste.png)

## Çalıştır

```bash
pip install -r requirements.txt
python -m lojistik_evrak --demo      # http://127.0.0.1:5001
```

Demo için API anahtarı gerekmez, 12 örnek PDF depoda hazır. `ANTHROPIC_API_KEY` tanımlıysa okuma işini Claude yapar.

## Nasıl çalışır

```mermaid
flowchart LR
  A[PDF] --> B[Metin] --> C[Alanları çıkar]
  C --> D{Kontroller}
  D -- temiz --> E[Otomatik geçer]
  D -- sorunlu --> F[Model bulguyla<br>yeniden okur]
  F --> D
  D -- hâlâ sorunlu --> G[İnsan düzeltir<br>ve onaylar]
```

| Dosya | Görevi |
| --- | --- |
| `cikarim.py` | PDF metni; kural tabanlı ve Claude çıkarıcı |
| `modeller.py` | Türkçe sayı ve tarih çevirme, veri modeli |
| `dogrulama.py` | Vergi no sağlaması, toplamlar, belgeler arası karşılaştırma |
| `depo.py` | Kayıt, düzeltme, geçmiş |
| `tahmin.py` | Varış süresi tahmini |
| `muhasebe.py` | Fatura kaydı, banka eşleştirme, vade, KDV özeti, mizan |
| `web.py` | Arayüz ve JSON API |

## Muhasebe bölümü

![Muhasebe ekranı](docs/muhasebe.png)

| Muhasebe elemanının işi | Programın yaptığı |
| --- | --- |
| Gelen faturayı kontrol etmek | Mükerrer kayıt, KDV oranı, toplam, vergi no ve faturanın kime kesildiği kontrol edilir |
| Hesap kodunu seçmek | Açıklamaya ve firmanın geçmişine bakıp önerir, emin değilse seçimi boş bırakır |
| Yevmiye fişi yazmak | Kişi onaylayınca borcu ve alacağı eşit fiş oluşur |
| Banka ekstresini işlemek | Kesin eşleşeni kaydeder, kısmi ya da belirsiz ödemeyi nedeniyle birlikte insana bırakır |
| Vade takibi | Geciken alacak ve borçları gün sayısıyla sıralar |
| Ay sonu KDV'si | 391 ve 191 hesaplarından ödenecek ya da devreden tutarı çıkarır |

Fiş değiştirilemez ve silinemez; bunu veritabanı kuralı engeller. Yanlış kayıt ters fişle düzeltilir. Tutarlar kuruş olarak tam sayı tutulur.

## Tasarım kararları

- **Model sadece okur, hesap yapmaz.** Alanlar belgede yazdığı gibi metin olarak alınır. `1.240,00` değerinin 1240 mı 1,24 mü olduğuna kod karar verir.
- **Doğru görünmek yetmez.** Vergi numarasının son hanesi, kalem tutarları ve toplamlar yeniden hesaplanır.
- **Yeniden okutmada hile yolu kapalı.** Modele bulunan tutarsızlık gösterilir, ama "belgenin kendisi hatalıysa değiştirme" denir. Amaç belgeyi düzeltmek değil, doğru okumak.
- **Aynı dosya iki kez girmez.** Belge içeriğinin özeti (SHA-256) anahtar olarak kullanılır.

## Ölçüm

`python degerlendir.py` 60 yapay sevkiyat, yani 180 belge üretip ölçer:

| | Sonuç |
| --- | --- |
| Tanıdığı şablonda doğru okunan alan | %100 |
| Tanımadığı şablonda doğru okunan alan | %0 |
| Bilerek bozulan sevkiyatı yakalama | 13/13, boş alarm 0/32 |
| İnsana sorulmadan geçen belge | 126/180, bunlarda yanlış okunan 0 |

İkinci satır projenin neden dil modeline ihtiyaç duyduğunu gösterir: kurallar yeni bir şablonda hiç işe yaramaz. İyi tarafı, yanlış okumak yerine hepsini insana gönderir.

`python degerlendir_muhasebe.py` muhasebe önerilerini ölçer:

| | İlk ölçüm | Düzeltmeden sonra |
| --- | --- | --- |
| Hesap önerisi, "emin" denip yanlış olan | 38 açıklamalık listede 1/21, yeni 28 açıklamada 2/9 | 0/20 ve 0/7 |
| Banka, otomatik eşleşip yanlış olan | 11/448 | 0/463 (yeni üretilmiş ekstrelerde) |
| Banka, insana kalan hareket | 295/743 | 289/752, bunların 253 tanesinde öneri doğru |

Bankadaki 11 hata, avans ödemesinin aynı tutardaki faturaya yazılmasıydı. Artık açıklamada avans, iade ya da teminat geçiyorsa ve firma adı tam uymuyorsa karar insana kalıyor. Hesap önerisinin zayıf yanı kelime listesi: yeni 28 açıklamanın yalnızca 12 tanesinde doğru hesabı buldu, kalanında çoğunlukla "bilmiyorum" dedi. Claude'un işe yarayacağı yer burası, `--claude` ile ölçülür. İki açıklama listesi de düzeltmede kullanıldı, bu yüzden 0 sonucu yeni faturalar için garanti değildir.

Varış süresi modeli (`python -m lojistik_evrak.tahmin`) simülasyon verisinde hatayı 2,16 saatten 1,71 saate indiriyor. "En geç" tahmini ise seferlerin %90'ını kapsamalıyken %86'sını kapsıyor; kullanmadan önce ayarlanmalı.

## Sınırlar

- Bütün belgeler ve firmalar uydurma. Gümrük belgesi gerçek beyannameden çok daha basit.
- Claude ile okuma yolu sahte istemciyle test edildi; gerçek belgelerde başarısı ölçülmedi. `python degerlendir.py --claude` ile ölçülebilir.
- Taranmış (görüntü) PDF okunmaz, önce OCR gerekir.
- Muhasebe bölümü ön muhasebe içindir, resmî defter ya da beyanname yerine geçmez. Tevkifatlı ve dövizli fatura, stok, bordro ve önceki aydan devreden KDV yok. Hesap seçimleri bir mali müşavire onaylatılmalı.
- Kullanıcı girişi yok; işlemi yapan kişinin adı elle yazılıyor. İnternete açmadan önce giriş eklenmeli.

## Test

```bash
pip install pytest && pytest
```
