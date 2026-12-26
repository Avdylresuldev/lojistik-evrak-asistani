# Lojistik Evrak Asistanı

Fatura, irsaliye ve gümrük belgelerini PDF'den okur, içindeki matematiği kontrol eder ve aynı sevkiyatın belgelerini birbiriyle karşılaştırır. Şüpheli belge insana gider, temiz belge kendiliğinden geçer.

*Reads invoices, waybills and customs forms from PDF, validates the numbers, cross-checks documents of the same shipment, and sends only doubtful ones to a person.*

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
| `web.py` | Arayüz ve JSON API |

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

Varış süresi modeli (`python -m lojistik_evrak.tahmin`) simülasyon verisinde hatayı 2,16 saatten 1,71 saate indiriyor. "En geç" tahmini ise seferlerin %90'ını kapsamalıyken %86'sını kapsıyor; kullanmadan önce ayarlanmalı.

## Sınırlar

- Bütün belgeler ve firmalar uydurma. Gümrük belgesi gerçek beyannameden çok daha basit.
- Claude ile okuma yolu sahte istemciyle test edildi; gerçek belgelerde başarısı ölçülmedi. `python degerlendir.py --claude` ile ölçülebilir.
- Taranmış (görüntü) PDF okunmaz, önce OCR gerekir.
- Kullanıcı girişi yok; internete açmadan önce eklenmeli.

## Test

```bash
pip install pytest && pytest
```
