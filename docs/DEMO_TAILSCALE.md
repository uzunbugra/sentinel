# Kendi bilgisayarından demo: Docker Compose + Tailscale Funnel

SentinelFlow her zamanki Docker Compose kurulumuyla geliştiricinin bilgisayarında çalışır.
Hocaların veya danışmanın kendi cihazlarından açması gerektiğinde,
[Tailscale Funnel](https://tailscale.com/kb/1223/funnel) bilgisayardaki tek bir portu
geçici bir genel HTTPS adresine (`https://<makine>.<tailnet>.ts.net`) bağlar. Sunucu,
alan adı veya sertifika gerekmez. Adres yalnız bilgisayar açıkken ve Funnel açıkken
çalışır.

```
Hocanın tarayıcısı ──HTTPS──▶ Tailscale Funnel ──▶ 127.0.0.1:8088 (Caddy)
                                                   ├─ /api/*, /ws/*  ──▶ api:8000
                                                   └─ diğer her şey  ──▶ frontend:3000
```

Bu kurulumun parçaları:

| Dosya | Ne yapar |
|---|---|
| `deploy/funnel/compose.funnel.yml` | Compose override'ı: tüm portları yalnız `127.0.0.1`'e bağlar (Wi-Fi/LAN'dan erişilemez), web'i aynı-köken (`same-origin`) modunda derler, kayıt uç noktasını kapatır, 8088'de Caddy başlatır. |
| `deploy/funnel/Caddyfile` | Tek port üzerinden yönlendirme; `/metrics`, `/docs` ve kayıt dışarıya kapalı. |
| `scripts/funnel.ps1` | Yığını başlatır, sağlığı bekler, Funnel'ı açar ve paylaşılacak adresi yazar; `-Stop` ile kapatır. |

Komutlar PowerShell içindir ve repo kökünde çalıştırılır.

## 1. Bir kerelik hazırlık

1. **Docker Desktop** kurulu ve çalışıyor olmalı.
2. **Tailscale**'i kurun (<https://tailscale.com/download>) ve giriş yapın:

   ```powershell
   tailscale up
   ```

3. Funnel'ı tailnet'te bir kez açın. İlk `tailscale funnel` komutu, gerekiyorsa
   yönetici konsolunda HTTPS sertifikalarını ve Funnel'ı etkinleştirmek için bir bağlantı
   yazar; bağlantıyı açıp onaylayın. Ücretsiz kişisel plan yeterlidir.
4. Model paketini indirin ([Sprint 4 demosu §1](SPRINT4_DEMO.md#1-modeli-yükle-ve-servisleri-başlat)).
   Model yoksa uygulama çalışır ama ML alarmı üretilmez.

## 2. `.env`

`.env.example` dosyasını `.env` olarak kopyalayın ve en az `POSTGRES_PASSWORD`,
`NEO4J_PASSWORD`, `JWT_SECRET_KEY` değerlerini doldurun. Adres internete açılacağı için
güçlü, rastgele değerler kullanın:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

> **`.env` repoya eklenmez.** Dosya v2.4.0 dahil repodaydı ve git geçmişinde hâlâ **herkes
> tarafından okunabilir**. O değerleri kullanmayın; `JWT_SECRET_KEY`'i bilen herkes token
> üretebilir. Funnel'ı yeniden açmadan önce `.env` değerlerini yenileyin. Demo hesap
> parolaları da repoda tutulmaz (§4). Funnel yalnız demo süresince açılır.

`NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_WS_URL` ve `CORS_ORIGINS` bu kurulumda **gerekmez**:
web, açıldığı adresin `/api` ve `/ws` yollarını kullanır.

## 3. Başlatma

```powershell
.\scripts\funnel.ps1
```

Betik sırasıyla:

1. `docker compose -f docker-compose.yml -f deploy/funnel/compose.funnel.yml up -d --build`
   çalıştırır,
2. `http://127.0.0.1:8088/api/v1/system/health` yanıt verene kadar bekler,
3. `tailscale funnel --bg 8088` ile Funnel'ı açar,
4. paylaşılacak adresi yazar: `Paylaşılacak adres: https://<makine>.<tailnet>.ts.net`.

Funnel olmadan prova için `.\scripts\funnel.ps1 -LocalOnly` kullanın ve
<http://localhost:8088> adresini açın; hocaların göreceği ekranın aynısıdır. Görüntüler
değişmediyse `-NoBuild` ile yeniden derlemeden başlatabilirsiniz.

İlk açılışta Tailscale sertifikayı alırken ve DNS kaydı yayılırken adresin açılması birkaç
dakika sürebilir.

### Yeni sürüme geçmeden önce yedek

Yığın açılırken veritabanı şeması kendiliğinden yeni sürüme yükseltilir (SF-607). Önce yedek alın
ve yükseltmeyi yedeğin bir kopyasında deneyin. Yığın çalışırken, depo klasöründe:

```powershell
docker exec sentinelflow-postgres sh -c 'pg_dump -U sentinelflow -Fc sentinelflow > /tmp/demo.dump'
docker cp sentinelflow-postgres:/tmp/demo.dump "$HOME\sentinelflow-demo.dump"   # depo klasörünün dışında
docker exec sentinelflow-postgres sh -c 'createdb -U sentinelflow yukseltme_testi && pg_restore -U sentinelflow -d yukseltme_testi /tmp/demo.dump'
$composeFiles = @('-f', 'docker-compose.yml', '-f', 'deploy/funnel/compose.funnel.yml')
docker compose @composeFiles build api
docker compose @composeFiles run --rm --no-deps -e POSTGRES_DB=yukseltme_testi api python -m sentinelflow.database.migrate
docker exec sentinelflow-postgres dropdb -U sentinelflow yukseltme_testi
```

Sondan ikinci komut şema sürümünü (`003`) yazmalı. Yedek dosyası hesap bilgisi içerir: repoya
konmaz, paylaşılmaz.

## 4. Demo hesapları

Kayıt uç noktası bu kurulumda kapalıdır; hesaplar seed betiğiyle açılır. Parola komut
satırına değil ortam değişkenine verilir:

```powershell
$cred = Get-Credential -UserName analyst -Message 'Analist demo parolası'
$env:SEED_ADMIN_PASSWORD = $cred.GetNetworkCredential().Password
docker compose -f docker-compose.yml -f deploy/funnel/compose.funnel.yml exec -T -e SEED_ADMIN_PASSWORD api python scripts/seed_admin.py --role analyst --no-generate
Remove-Item Env:SEED_ADMIN_PASSWORD
```

Aynısını `--role viewer` için tekrarlayın. İlk admin hesabı da böyle açılır (`--role admin`);
sonraki hesapları admin, uygulamadaki **Kullanıcılar** sayfasından açar, kapatır ve parolalarını
sıfırlar. Parolalar
repoya yazılmaz; parola kasasında tutulur. v2.4.0'daki `demo-accounts.txt` parolaları
değiştirildi ve artık geçersizdir. Betik var olan
kullanıcıyı değiştirmez. Hocalara adres ve hesap bilgisini özel bir kanaldan iletin;
demodan sonra parolaları uygulamadaki **Parola değiştir** menüsünden değiştirin.

## 5. Demo akışı

[Sprint 5 demosu §3–4](SPRINT5_DEMO.md#3-analist-senaryosu-tarayıcıda) aynen geçerlidir;
`<alan>` yerine Funnel adresini kullanın.

### Detector ve sentetik işlemler

**Detector** (Kafka tüketicisi) bu kurulumda diğer servislerle birlikte başlar. İşlemleri
Neo4j'ye yazar, kural ve model alarmlarını üretir; alarmlar sayfa yenilenmeden canlı akışta
görünür. API'ye gönderilen demo işlemler (`POST /transactions`) Neo4j'ye yazılmaz. Ağ
grafiği son 24 saatin işlemlerini gösterir, bu yüzden demodan kısa süre önce repo kökünde
işlem gönderin:

```powershell
$composeFiles = @('-f', 'docker-compose.yml', '-f', 'deploy/funnel/compose.funnel.yml')
docker compose @composeFiles logs --tail 20 detector     # "Fraud Detector Service started!" görünmeli
docker compose @composeFiles run --rm --no-deps detector python -m sentinelflow.generator.main --no-dashboard -b 20 -m 10 -d 0.5 -f 0.3 -k kafka:29092 -t transactions
```

Son komut Kafka'ya 200 sentetik işlem gönderir (yaklaşık %30'u dolandırıcılık desenli).
Birkaç saniye içinde alarmlar panoya düşer, ağ grafiği sayfası da düğümleri ve halkaları
gösterir. v2.5.0'dan önce elle açılmış bir detector (`demo-detector`) kalırsa işlemleri yenisi
yerine o alabilir; `funnel.ps1` açılışta onu kaldırır. Betiksiz başlatıyorsanız önce
`docker rm -f demo-detector` yazın.

## 6. Kapatma

```powershell
.\scripts\funnel.ps1 -Stop     # genel adres kapanır, konteynerler yerelde çalışmaya devam eder
.\scripts\funnel.ps1 -Down     # Funnel kapanır ve konteynerler durur (veriler korunur)
```

`tailscale funnel status` ile Funnel'ın kapalı olduğunu doğrulayın.

## 7. Güvenlik notları

- Funnel açıkken adres **internetteki herkese açıktır**; yalnız demo süresince açın.
- Dışarıya yalnız 8088'deki ters vekil açılır. Veritabanı, Redis, Kafka, Neo4j ve yönetim
  arayüzleri yalnız `127.0.0.1`'de dinler; aynı Wi-Fi'deki cihazlar da erişemez.
- `/metrics`, `/docs`, `/redoc`, `/openapi.json` ve kayıt (`POST /auth/register`) dışarıya
  kapalıdır. Bu bilgisayarda API belgeleri <http://localhost:8000/docs> adresinde açık kalır.
- Bir adresten dakikada 10 hatalı girişten sonra API `429` döner (SF-606). Aynı ağdaki herkes
  tek adresten görünür. Başarılı girişler sayılmaz; aynı anda gelenler kısa süre sıra bekler.
  30'dan fazla kişi tam aynı anda girecekse `.env` içinde
  `SENTINELFLOW_RATE_LIMIT_LOGIN_FAILURES`'ı kişi sayısının üstüne çıkarın (ör. `40`; `0`
  kapatır); `-Down` sonrası yeniden başlatın.
- Yalnız sentetik demo verisi kullanılır; gerçek kişisel veri girilmez (KVKK).
- Bilgisayar uykuya geçerse veya ağ değişirse adres geçici olarak açılmaz. Demo sırasında
  uyku modunu kapatın.

## 8. Sorun giderme

| Belirti | Bakılacak yer |
|---|---|
| `Tailscale bulunamadı` | Tailscale kurulu mu; `tailscale version` |
| `Tailscale bağlı değil` | `tailscale up` |
| Funnel komutu bir bağlantı yazıp duruyor | Bağlantıyı açıp tailnet'te HTTPS ve Funnel'ı etkinleştirin, komutu tekrar çalıştırın |
| API 3 dakikada hazır olmadı | `docker compose -f docker-compose.yml -f deploy/funnel/compose.funnel.yml logs api caddy` |
| Logda `SchemaError` | Veritabanı yeni sürüme yükseltilemedi; veriler değişmedi. Mesaj nedenini yazar, `deploy/README.md` §4 "Şema" bölümüne bakın |
| Sayfa açılıyor, giriş başarısız | Hesap seed edildi mi (§4); `logs api` |
| Girişte "Çok fazla deneme yapıldı" | Yazan süre kadar bekleyin; ortak ağda sık oluyorsa sınırı yükseltin (§7) |
| Canlı alarm akışı bağlanmıyor | Tarayıcı konsolunda `wss://<adres>/ws/alerts`; `logs caddy` |
| Kafka işlemlerinin alarmları gelmiyor | `logs detector`; `logs api` içinde `Live detector alerts: reading Kafka topic` satırı |
| `port is already allocated` | 3000, 8000, 8088 vb. portu kullanan başka bir uygulama veya eski konteyner |
