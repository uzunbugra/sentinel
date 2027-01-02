# SentinelFlow API Referansı

> Bu belge `v2.4.1` rota tablosundan üretilmiştir. Değişmez kaynak(lar):
> interaktif Swagger (`http://localhost:8000/docs`) ve üretilen sözleşmedir
> (`sentinelflow-web/src/lib/api-schema.ts`). Rota değiştirdikten sonra
> `python scripts/export_openapi.py` çalıştırıp sözleşmeyi commit edin;
> CI eskimiş şemayı reddeder.

## Kimlik Doğrulama

İki yöntem vardır:

1. **JWT Bearer** — `POST /api/v1/auth/login` ile alınan `access_token` her
   istekte `Authorization: Bearer <token>` başlığında gönderilir.
2. **X-API-Key** — yalnızca `POST /api/v1/transactions` servis-to-servis
   besleme (üretici/ingestor) içindir. Sunucu tarafında `SENTINELFLOW_API_KEY`
   tanımlıysa bu değer `X-API-Key` başlığından beklenir.

### Roller

| Rol | Yetki |
| --- | --- |
| `viewer` | Salt okunur: listeler, detay, istatistik |
| `analyst` | Soruşturma: alert dismiss, case yönetimi, KYC tarama, risk skorlama |
| `admin` | Analistin yetkileri ve kullanıcı yönetimi (`/users`) |

Aşağıdaki tabloda **Auth** sütunu gereken asgari rolü gösterir.

## Hız sınırları

| İstek | Sayılan | Dakikada | Ayar |
| --- | --- | --- | --- |
| `POST /api/v1/auth/login` | istemci adresinden **hatalı** girişler | 10 | `SENTINELFLOW_RATE_LIMIT_LOGIN_FAILURES` |
| `POST /api/v1/auth/refresh` | istemci adresinden istekler | 60 | `SENTINELFLOW_RATE_LIMIT_REFRESH` |
| `POST /api/v1/risk/score` ve `POST /api/v1/transactions` | kullanıcının istekleri, iki uç birlikte | 120 | `SENTINELFLOW_RATE_LIMIT_SCORING` |

Sınır aşılınca `429` döner; `Retry-After` başlığı ve gövdedeki `detail.retry_after` beklenecek
saniyeyi verir (`detail.code` = `rate_limited`). `0` o sınırı kapatır. Aynı adresten aynı anda
10'dan fazla giriş gelirse fazlası hemen reddedilmez, önündekilerin sonucunu en çok 5 saniye bekler. `X-API-Key` ile besleme
sınırlanmaz. Hatalı girişler hesabı kilitlemez; kilit, adresi bilen herkesin bir hesabı
kapatabilmesi demek olurdu.

## Uç Noktalar

### Users — kullanıcı yönetimi

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| GET | `/api/v1/users` | Bütün hesaplar | admin |
| POST | `/api/v1/users` | Hesap açar (`201`); kayıt kapalıyken de çalışır. Ad veya e-posta doluysa `409` (`username_taken`, `email_taken`) | admin |
| PATCH | `/api/v1/users/{user_id}` | `role` ve/veya `active`: rol değiştirir, hesabı kapatır veya açar | admin |
| POST | `/api/v1/users/{user_id}/reset-password` | Yeni parola verir (`204`) | admin |

- Son etkin admin kapatılamaz ve rolü düşürülemez: `409` `last_admin`.
- Hesap kapatılınca erişim token'ları hemen reddedilir, refresh token'lar iptal edilir, canlı
  alarm bağlantısı en geç bir dakika içinde kapanır.
- Parola sıfırlanınca refresh token'lar iptal edilir; verilmiş erişim token'ı süresi dolana
  kadar (en çok 30 dk) geçerli kalır. Hemen kesmek için hesabı kapatın.
- Parola hiçbir yanıtta ve logda bulunmaz. `422` yanıtları gönderilen değeri (`input`)
  tekrarlamaz; bu bütün uçlar için geçerlidir.

### System & Monitoring — herkese açık

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| GET | `/` | Kök karşılama | — |
| GET | `/api/v1/system/health` | Sağlık kontrolü (`api`, `database`, `ml_model`); biri sağlıksızsa `degraded` | — |
| GET | `/api/v1/system/stats` | Sistem istatistikleri | — |
| GET | `/metrics` | Prometheus metrikleri | — |

### Authentication

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| POST | `/api/v1/auth/login` | Kullanıcı girişi, JWT verir | — |
| POST | `/api/v1/auth/register` | Yeni kullanıcı kaydı (bootstrap amaçlı). `SENTINELFLOW_REGISTRATION_ENABLED=false` iken `403 registration_disabled`; üretimde kapalı tutulur | — |
| POST | `/api/v1/auth/refresh` | Refresh token ile yeni erişim token'ı | — (refresh token gövdede) |
| GET | `/api/v1/auth/me` | Oturumdaki kullanıcı | JWT |
| POST | `/api/v1/auth/logout` | Gövdede refresh token varsa yalnız o oturumu kapatır; yoksa kullanıcının bütün oturumlarını | refresh token gövdede veya JWT |
| POST | `/api/v1/auth/change-password` | Parola değiştirme | JWT |

### Transactions

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| POST | `/api/v1/transactions` | Dolandırıcılık analizi için işlem gönderimi (gerçek zamanlı skorlama) | JWT (`analyst`/`admin`) **veya** `X-API-Key` |
| GET | `/api/v1/transactions?iban=…&limit=20` | Bir hesabın kayıtlı son işlemleri (gönderdiği ve aldığı), en yeni önce. `fraud_score`, model skorlamadıysa `null`. Saklama süresi dolan işlemler görünmez | viewer |

### Alerts (`viewer`+)

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| GET | `/api/v1/alerts` | Alert listesi (filtre/sayfalama; `search`: alarm kimliği, işlem kimliği veya IBAN'ın tamamı) | viewer |
| GET | `/api/v1/alerts/stats` | Alert istatistikleri | viewer |
| GET | `/api/v1/alerts/{alert_id}` | Alert detayı (kanıt dahil; `ml_model` alarmında model sürümü ve ilk 5 katkı) | viewer |
| POST | `/api/v1/alerts/{alert_id}/dismiss` | Yanlış pozitif olarak kapat | analyst |
| POST | `/api/v1/alerts/{alert_id}/link-case/{case_id}` | **Deprecated** — `POST /api/v1/cases/{case_id}/alerts` ile aynı kurallar | analyst |

### Cases

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| GET | `/api/v1/cases` | Case listesi | viewer |
| GET | `/api/v1/cases/stats` | Case istatistikleri | viewer |
| GET | `/api/v1/cases/assignees` | Vaka atanabilecek kişiler: açık analist ve yönetici hesapları | analyst |
| GET | `/api/v1/cases/{case_id}` | Case detayı | viewer |
| GET | `/api/v1/cases/{case_id}/events` | Audit timeline, en yeni önce (`page`, `page_size`, `event_type`) | viewer |
| POST | `/api/v1/cases` | Alarmlardan vaka oluştur — atomik, `201` | analyst |
| PATCH | `/api/v1/cases/{case_id}` | Durum / öncelik / atama / not / çözüm | analyst |
| POST | `/api/v1/cases/{case_id}/alerts` | Mevcut vakaya alarm bağla (`{"alert_id"}`, idempotent) | analyst |
| POST | `/api/v1/cases/{case_id}/assign` | Vakayı ata; açık bir analist veya yönetici hesabı değilse `422 unknown_assignee` | analyst |
| POST | `/api/v1/cases/{case_id}/add-alert/{alert_id}` | **Deprecated** — `POST /cases/{case_id}/alerts` ile aynı | analyst |

Vaka iş akışının kuralları (durum geçişleri, SLA, `409`/`422` hata kodları, olay
türleri ve sıralaması) [`docs/contracts/sprint3-case-api.md`](contracts/sprint3-case-api.md)
içinde tanımlıdır. Tüm yazma işlemleri tek transaction'dır; hata olursa hiçbir
kayıt yazılmaz.

### Graph (Neo4j sorguları)

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| GET | `/api/v1/graph/data` | Görselleştirme için işlem ağı grafiği | viewer |
| GET | `/api/v1/graph/rings` | Son 7 günün (`hours`) para halkaları; arama 10 saniyede bitmezse `504` | viewer |
| GET | `/api/v1/graph/account/{iban}` | Hesap bazlı işlem komşuluğu | viewer |

Neo4j çalışmıyorsa veya sorgu başarısız olursa üç adres de `503` döner; örnek veri döndürülmez.

### Chat (asistan)

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| POST | `/api/v1/chat` | Sohbet yanıtı (fraud açıklaması vb.) | viewer |
| GET | `/api/v1/chat/suggestions` | Öneri sorular | viewer |
| GET | `/api/v1/chat/knowledge/{fraud_type}` | Fraud tipine göre bilgi kartı | viewer |

### Machine Learning

Sözleşme: `docs/contracts/sprint4-ml-api.md` §4, karar: ADR 0003. Model offline
eğitilir; API yalnız `SENTINELFLOW_MODEL_DIR` (varsayılan `models/fraud/current`)
altındaki artifact'i açılışta yükler. Model yoksa API çalışır, `ml_model` `degraded` olur.

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| GET | `/api/v1/ml/models` | Aktif model ve metrikleri; her zaman `200`, `status` = `loaded` \| `not_loaded` \| `invalid` | viewer |
| GET | `/api/v1/ml/features` | Servis edilen özellik seti (`fs-1`, model girdi sırasıyla) | viewer |

### Risk Scoring

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| POST | `/api/v1/risk/score` | Tek işlem skoru + log-odds katkıları; hesap geçmişini okur, yazmaz. Model yoksa `503 model_not_loaded` | analyst |
| GET | `/api/v1/risk/stats` | Skorlama sayaçları, ortalama gecikme ve hesap geçmişi sayaçları (`history`) | viewer |

`POST /api/v1/transactions` geçmişi kaydeden tek yoldur: `fraud_score` ve
`model_version` model yoksa `null` döner; skor eşiği geçerse `ml_model` alarmı
evidence içinde model sürümü, eşik ve ilk 5 katkıyla oluşturulur. Aynı işlem tekrar
gelirse mevcut alarm döner, yeniden yayınlanmaz. Geçmiş PostgreSQL'e
de yazılır ve açılışta yüklenir: yeniden başlatmadan sonra `risk/stats` →
`history.recorded` yüklenen işlem sayısından başlar.

### KYC & Compliance

| Method | Path | Açıklama | Auth |
| --- | --- | --- | --- |
| POST | `/api/v1/kyc/screen` | Müşteri PEP & yaptırım listesi taraması | analyst |

### WebSocket

| Path | Açıklama | Auth |
| --- | --- | --- |
| `ws://<host>:8000/ws/alerts` | Canlı alert yayını | JWT (`viewer`+), ilk mesajda |

Bağlantı açılınca istemci 10 saniye içinde ilk mesaj olarak erişim token'ını gönderir.
Token URL'ye yazılmaz, çünkü URL'ler vekil loglarına düşer:

```json
{"type": "auth", "token": "<access_token>"}
```

Sunucu token'ı kabul edince `{"type": "connection", ...}` yanıtını verir; alarmlar ancak
bundan sonra gelir. `ping` metnine `{"type": "pong"}` döner.

| Kapanış kodu | Anlam | İstemci ne yapar |
| --- | --- | --- |
| `4401` | Token yok, geçersiz veya süresi doldu; ya da hesap kapatıldı | Token'ı yeniler, yeniden bağlanır |
| `4408` | 10 saniyede token gelmedi | Yeniden bağlanır |
| `1011` | Sunucu hatası | Bekleyip yeniden bağlanır |

Açık bağlantı token'ın süresi dolduğu anda kapanır. Hesabın hâlâ açık olduğu dakikada bir
denetlenir.

## Durum Kodları

| Kod | Anlam |
| --- | --- |
| `200/201` | Başarı |
| `401` | Kimlik yok/geçersiz (veya `X-API-Key` eksik/hatalı) |
| `403` | Rol yetkisiz (ör. viewer POST denemesi) |
| `404` | Kayıt yok |
| `409` | Çakışma: dolu kullanıcı adı, son yönetici, başka vakaya bağlı alarm, izin verilmeyen durum geçişi |
| `422` | Gönderilen değer geçersiz; yanıt değeri tekrarlamaz |
| `429` | Hız sınırı aşıldı; `Retry-After` kadar bekleyin |
| `503` | Model yüklü değil ya da Neo4j veya veritabanı yanıt vermiyor |
| `504` | Halka araması 10 saniyede bitmedi |

## Örnek: Giriş ve Korumalı Çağrı

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "<user>", "password": "<password>"}' | jq -r .access_token)

curl -s http://localhost:8000/api/v1/alerts \
  -H "Authorization: Bearer $TOKEN"
```

## Örnek: Servis-to-Servis Besleme (X-API-Key)

```bash
curl -X POST http://localhost:8000/api/v1/transactions \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $SENTINELFLOW_API_KEY" \
  -d '{"sender_iban": "TR...", "receiver_iban": "TR...", "amount": 1500, "description": "kira"}'
```