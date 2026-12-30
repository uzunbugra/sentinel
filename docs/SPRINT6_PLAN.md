# Sprint 6 Planı — Güvenli canlı akış, ölçüm ve kullanıcı yönetimi (TASLAK)

**Durum:** Taslak. §4'teki kararlar ekipçe verilmeden iş başlamaz.
**Tarih:** 4 – 22 Ocak 2027 (15 iş günü, öneri)
**Sorumlu:** Yusuf Eren Bozkurt (GitHub: `YusuffEren`) (öneri; bkz. §4)
**İnceleme:** Buğra Uzun (@uzunbugra), Alper Tekin (@alper-tekin)
**Plan tabanı:** `develop` @ `587f658` (v2.4.0 + 7 commit, 26 Aralık 2026)
**Sprint teması:** Demoda görülen akışı güvenli ve eksiksiz yapmak, sistemin hızını ölçmek ve
kullanıcı yönetimini web'e taşımak

Bu belge çalışma kapsamını tanımlar; işlerin yapıldığını göstermez. Süreler kişi-gün
tahminidir.

## 1. Sprint hedefi

1. Canlı alarm akışına (`/ws/alerts`) yalnız giriş yapmış kullanıcılar bağlanabilir.
2. Kafka'dan gelen işlemlerin alarmları da sayfa yenilenmeden canlı akışta görünür; detector
   elle `docker run` yazmadan compose ile başlar.
3. Uçtan uca gecikme ve Kafka verimi tekrar üretilebilir bir betikle ölçülür, sonuç repoda durur.
4. Yönetici, web'den hesap açabilir, rol değiştirebilir ve hesabı kapatabilir.
5. Servis yeniden başladığında modelin kullandığı hesap geçmişi kaybolmaz.
6. v2.5.0, Funnel adresinde yapılan kabul testinden sonra yayımlanır.

## 2. Neden bu hedef ve mevcut durum

Sprint 5 kapandı (20/20 iş), açık issue veya PR yok. Aşağıdakiler `develop` üzerinde kod
okunarak doğrulandı:

| Bulgu | Kaynak | Etki |
|---|---|---|
| `/ws/alerts` bağlantıyı kimlik sormadan kabul ediyor | `api/websocket.py`; `deploy/funnel/Caddyfile` `/ws/*` yolunu dışarı açıyor | Funnel açıkken adresi bilen herkes canlı alarmları (ad, IBAN, tutar) alabilir. Demo verisi sentetik, ama giriş zorunluluğu burada delinmiş oluyor |
| Canlı akışa yalnız `POST /transactions` alarmları gidiyor | `broadcast_alert` yalnız `api/routes/transactions.py`'den çağrılıyor; API, Kafka `alerts` konusunu okumuyor | Detector alarmları listede görünür, canlı akışta görünmez |
| Detector compose servisi değil | `docker-compose.yml`; `DEMO_TAILSCALE.md` §5 | Demoda elle başlatılıp elle siliniyor |
| Hesap geçmişi süreç belleğinde | ADR 0003 §4; `ml/features/engine.py` | Yeniden başlatınca sayaçlar sıfırlanır, model geçmişsiz skorlar |
| Uçtan uca gecikme ve Kafka verimi ölçülmedi | `docs/ml/README.md` §6, `docs/architecture.md` §9 | Final raporunda verilecek sayı yok; SF-510'daki süreler tek tek isteklerden |
| Kullanıcı yönetimi API'si yok | `api/routes/auth.py`; `SPRINT5_PLAN.md` §11 | Hesaplar yalnız `scripts/seed_admin.py` ile açılıyor |
| İstek hızı sınırı yok | `docs/architecture.md` §7 | Hatalı girişte hesap kilidi var, ama IP başına sınır yok |
| Şema `create_all` ile kuruluyor | `database/postgres.py`; `deploy/README.md` §9 | Var olan tabloyu değiştiren bir sürüm güncellenemez |
| Detector'ın metriği yok | `/metrics` yalnız API sayaçlarını veriyor | Kafka tarafı izlenemiyor |

## 3. Kapasite ve çalışma modeli

- Bir kişi × 15 gün = 15 kişi-gün. Planlanan: P0 7 + P1 6 = **13**. Tampon: **2**.
- P2 işler yalnız tampon kalırsa veya ikinci bir kişi katılırsa başlar.
- Her iş ayrı branch ve küçük PR (hedef ~400 net satırdan az): `yusuf/s6-ws-auth` gibi.
- `develop`'a PR; Buğra veya Alper inceler (CODEOWNERS). API değişince OpenAPI şeması ve web
  tipleri (`api-schema.ts`) aynı PR'da yenilenir.

## 4. Sprint başında verilecek kararlar

| Karar | Seçenekler | Öneri | Karar veren |
|---|---|---|---|
| Sprint tarihi | 4–22 Ocak; final sınavlarından sonra | Sınav takvimine göre ekip seçer | Ekip |
| Kim çalışıyor | Yalnız Yusuf; üç kişi | Üç kişi olursa SF-602/605 Buğra, SF-604 web tarafı Alper | Ekip |
| Final raporu teslim tarihi | — | Yakınsa SF-603 ilk haftaya alınır | Ekip |
| WebSocket kimliği | İlk mesajda token; URL'de token; kısa ömürlü tek kullanımlık bilet | İlk mesajda token: URL'de olmadığı için loglara yazılmaz, yeni uç nokta gerekmez | Buğra |
| Hesap geçmişinin kaynağı | PostgreSQL `transactions_summary` tablosundan yükleme; Redis | PostgreSQL: tablo şemada var ama kullanılmıyor, yeni bağımlılık gelmez | Buğra |
| `mlops/` paketi | Bağlama; kaldırma; olduğu gibi bırakma | SF-609'da kaldırma (önce arşiv etiketi) | Ekip |

## 5. Backlog

| İş | Öncelik | Gün | Teslim / kabul özeti |
|---|---|---:|---|
| SF-600 v2.4.1 sürümü | P0 | 0.5 | **Sürümden önce:** aşağıdaki kimlik bilgisi yenileme listesi tamamlanır. Sonra `develop`'taki düzeltmeler `main`'e çıkar. Kabul: liste işaretli, `main`'de `.env` ve `demo-accounts.txt` yok, etiket ve Release var. Yerelde `main`'e geçmeden önce `.env` yedeklenir. |
| SF-601 Canlı akışta kimlik doğrulama | P0 | 1.5 | Geçerli token gelmeden alarm gönderilmez; süre aşımında veya geçersiz token'da bağlantı kapanır; token süresi dolunca web yenileyip tekrar bağlanır. Test: tokensız, geçersiz, süresi dolmuş, kapatılmış hesap, geçerli viewer. Funnel adresinde tokensız bağlantı alarm almaz. |
| SF-602 Detector compose servisi ve canlı alarmları | P0 | 2 | Detector ayrı bir compose profiliyle başlar. API `alerts` konusunu okuyup WebSocket'e yayınlar; aynı `alert_id` iki kez yayınlanmaz. Kafka yokken API açılmaya devam eder. `DEMO_TAILSCALE.md` §5 ve `funnel.ps1` güncellenir. Kabul: üreticinin gönderdiği şüpheli işlem, sayfa yenilenmeden panoda görünür. |
| SF-603 Performans ölçümü | P0 | 2 | Betik iki yolu ölçer: `POST /transactions` ve Kafka → detector → alarm. Çıktı: p50/p95/p99 gecikme, işlem/sn, hata sayısı, donanım ve commit. ADR 0003 hedefi (servis skoru p95 ≤ 30 ms) ile karşılaştırılır. Sonuç `reports/` altında; hedef tutmazsa sayı olduğu gibi yazılır. |
| SF-604 Kullanıcı yönetimi | P1 | 2.5 | Yalnız admin: `GET/POST /users`, rol değiştirme, kapatma/açma, parola sıfırlama ve web'de `/users` sayfası. Son admin kapatılamaz veya düşürülemez; kapatılan hesabın oturumları düşer. Parola yanıtta veya logda görünmez. Birim testleri ve bir Playwright senaryosu. **Bağımlılık:** şema değişikliği gerekirse önce SF-607. |
| SF-605 Kalıcı hesap geçmişi | P1 | 2.5 | İşlemler kaydedilir, açılışta son 7 gün geçmişe yüklenir. ADR 0003 §4 güncellenir. Kabul: aynı işlem dizisi, araya yeniden başlatma girince de aynı özellik vektörlerini verir; `risk/score` hâlâ yazmaz. Etkisi SF-603 betiğiyle önce/sonra ölçülür. **Bağımlılık:** şema değişikliği gerekirse önce SF-607. |
| SF-606 İstek hızı sınırı | P1 | 1 | Giriş, token yenileme ve skorlama uçlarında sınır; aşınca `429` ve `Retry-After`. Ters vekil arkasında gerçek istemci adresi yalnız güvenilen vekilden okunur. |
| SF-607 Şema güncelleme yolu | P2; SF-604 veya SF-605 şema değiştirirse **P0** | 1 | Alembic açılıştan önce çalışır; `create_all` ile kurulmuş mevcut veritabanı için geçiş adımı yazılır. **Yükseltme testi:** mevcut veritabanının yedeği ayrı bir veritabanına yüklenir ve yükseltilir; tablo satır sayıları korunur, API yeni şemayla açılır, giriş ile alarm ve vaka listesi çalışır. Yedek dosyası repoya konmaz. |
| SF-608 Detector metrikleri | P2 | 1 | İşlenen işlem, alarm, hata ve gecikme Prometheus'tan okunur; uyarı kuralı eklenir. |
| SF-609 Kullanılmayan kod | P2 | 0.5 | `mlops/` (~4.000 satır) uygulamada kullanılmıyor, yalnız testleri içe aktarıyor. §4 kararına göre işlem yapılır. |
| SF-610 Kabul testi ve v2.5.0 | P0 | 1 | §7 kapıları Funnel adresinde denenir (hız sınırı provası dahil: hatalı girişler `429` alır, aynı ağdan normal giriş sürer; aynı ağdan 10'dan fazla kişi aynı anda doğru parolayla girer, `429` alan olursa demo için `SENTINELFLOW_RATE_LIMIT_LOGIN_FAILURES` yükseltilir), `docs/SPRINT6_DEMO.md` yazılır, sürüm çıkar. |

P0: 7 gün, P1: 6 gün, P2: 2.5 gün.

### SF-600: kimlik bilgisi yenileme (v2.4.1 öncesi)

`.env` ve `demo-accounts.txt` git geçmişinde herkese açık kalır; dosyaları `main`'den silmek
eski değerleri geçersiz kılmaz. Bu yüzden aşağıdakiler sürümden **önce** tamamlanır. Değerler
buraya, PR'a veya issue'ya yazılmaz; yalnız kimin, ne zaman yaptığı yazılır.

- [ ] Demo bilgisayarında `POSTGRES_PASSWORD`, `NEO4J_PASSWORD` ve `JWT_SECRET_KEY`: 24 Aralık
  2026'da değiştirildi. Eski veritabanı parolalarının ve eski anahtarla imzalanmış bir token'ın
  reddedildiği denenir.
- [ ] Demo hesapları (`demo-accounts.txt`): parolalar 24 Aralık 2026'da değiştirildi. Eski
  parolalarla girişin reddedildiği denenir.
- [ ] Repodaki `.env` ile kurulum yapmış diğer ekip bilgisayarları: her üye kendi kurulumunda
  bu üç değeri yeniler veya o değerleri kullanmadığını yazar.
- [ ] Bu değerler başka bir yerde (başka servis, kişisel hesap) kullanıldıysa orada da değiştirilir.

### Şema değişikliği ve SF-607

SF-604 ve SF-605'in ilk adımı şema kontrolüdür ve sonucu ilgili PR'da yazılır. Bugünkü koda
göre ikisi de şema değişikliği gerektirmiyor: `users` tablosunda rol ve durum alanları,
`transactions_summary` tablosunda geçmiş için gereken alanlar (işlem kimliği, zaman, gönderen,
alıcı, tutar) var. Tasarım yeni bir sütun, indeks veya kısıt isterse:

- SF-607 P0 olur ve o işten **önce** birleşir; 1 günü tampondan alınır (tampon 2 → 1).
- Değişiklik Alembic migration'ı olarak gelir ve yukarıdaki yükseltme testi o PR için de geçer.

## 6. Sıra ve bağımlılıklar

1. **1. hafta:** SF-600 → SF-601 → SF-602. Güvenlik düzeltmesi önce gelir; SF-601 bitmeden
   Funnel açılmaz. SF-602 aynı WebSocket kodunu değiştirdiği için SF-601'den sonra başlar.
2. **2. hafta:** SF-603 (ilk ölçüm) → SF-605 (sonrasında tekrar ölçüm) → SF-606.
3. **3. hafta:** SF-604 → SF-610. Tampon kalırsa SF-607, SF-608, SF-609.

SF-604 veya SF-605 şema değişikliği gerektirirse SF-607 bu sırada o işin önüne geçer (§5).

Gecikirsek ilk çıkarılacak iş SF-604, ikinci SF-605'tir. P0 işler çıkarılmaz.

## 7. Sprint bitiş kapıları

- v2.4.1'den önce kimlik bilgisi yenileme listesi (§5) tamamlandı; eski değerler reddediliyor.
- Şema değiştiyse mevcut veritabanının yedeğinden yükseltme testi geçti ve sonucu PR'da yazılı.
- Tokensız WebSocket bağlantısı Funnel adresinde hiçbir alarm almıyor.
- Kafka'ya gönderilen şüpheli işlemin alarmı analist ve viewer panosunda canlı görünüyor.
- Performans raporu repoda ve betik ikinci bir kişinin bilgisayarında çalışıyor.
- Admin yeni bir analist hesabı açıyor, hesap giriş yapıyor, kapatılınca giriş yapamıyor.
- API ve detector yeniden başlatıldıktan sonra hesap geçmişi yerinde.
- Tekrarlanan hatalı girişler `429` alıyor; normal kullanım sınıra takılmıyor.
- CI yeşil. `lightgbm` ve `pillow` CVE istisnaları yeniden kontrol edildi; düzeltilmiş sürüm
  varsa istisna kaldırıldı.
- Repoda, issue'larda ve ekran görüntülerinde sır yok (`AGENTS.md`).

P1 bir iş ekip kararıyla çıkarılırsa ona ait kapı da düşer ve bu belgeye not edilir.

## 8. Riskler

| Risk | Etki | Önlem |
|---|---|---|
| Final sınavlarıyla çakışma | Kapasite düşer | Tarih §4'te kararlaştırılır; önce P0 |
| Ölçüm, demo bilgisayarının yüküne bağlı | Sayılar karşılaştırılamaz | Donanım yazılır, her ölçüm en az üç kez yapılır |
| API ve detector ayrı geçmiş tutuyor | Aynı işlem iki yoldan gelirse skorlar farklı çıkabilir | Dağıtım başına tek besleme yolu kuralı (ADR 0003 §4); SF-605'te demo düzeni netleştirilir |
| Geçmişi kaydetmek besleme yolunu yavaşlatır | Gecikme artar | SF-603 ile önce/sonra ölçülür |
| Hız sınırı demoda ortak ağdaki herkesi engeller | Hocalar giremez | Sınır ayarlanabilir olur, Funnel adresinde prova edilir |

## 9. Sprint dışında

- Yeni model eğitimi, GNN veya başka model ailesi.
- Sunucuya kurulum, Kubernetes, çok kopyalı API.
- Gerçek müşteri verisi veya resmî yaptırım listesi bağlantısı.
- E-posta ile parola sıfırlama, SSO.
- Tasarımın yenilenmesi.
