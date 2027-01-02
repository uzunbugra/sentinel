# Tarayıcı testleri (SF-404)

Playwright testleri gerçek API'ye ve web'in production build'ine karşı koşar.

| Dosya | Senaryo |
|---|---|
| `analyst-flow.spec.ts` | Analist girişi → alarm → "Vaka Oluştur" → vaka detayı → durum değişikliği → listeden kişi seçip atama → işlem geçmişinde `case_created`, `alert_linked_to_case`, `case_status_changed`, `case_assigned` |
| `viewer-permissions.spec.ts` | Viewer alarmı ve vakayı okur; "Vaka Oluştur", "Reddet" ve vaka işlemleri görünmez. API de viewer'ın `PATCH /cases`'ini 403 ile reddeder |
| `model-state.spec.ts` | Model yüklü değilken panodaki aktif model kartı "Yüklü model yok" der. `/ml/models` 500 döndüğünde kart hata ve "Tekrar dene" gösterir (bu hata Playwright route ile üretilir) |
| `score.spec.ts` | Analist dashboard başlığından Skorlama'ya gider. Modelsiz API 503 döndüğü için sayfa "Model yüklü değil" der. Route ile verilen skor cevabında karar, skor, eşik ve ilk 5 katkı görünür. Viewer bağlantıyı ve formu görmez, API de viewer'ın `POST /risk/score`'unu 403 ile reddeder (SF-521) |
| `demo-transaction.spec.ts` | Analist dashboard'daki "Demo işlem gönder" formuyla sentetik bir işlem gönderir. Modelsiz API işlemi kaydeder ama skorlamaz ve form bunu söyler. Route ile verilen dolandırıcılık cevabında alarm kimliği ve "Alarmı aç" bağlantısı görünür. Viewer formu görmez (SF-523) |
| `change-password.spec.ts` | Viewer başlıktaki menüden parolasını değiştirir. Yanlış mevcut parola "Mevcut parola yanlış." der. Değişiklikten sonra eski parola 401 alır, yenisiyle giriş yapılır. Test sonunda seed parolası API ile geri yüklenir (SF-524) |
| `alert-search.spec.ts` | Viewer alarmı kimliğinin tamamıyla arar; olmayan kimlikte liste boş kalır |
| `kyc.spec.ts` | Analist başlıktan Müşteri taraması'na gider; örnek listeler uyarısı görünür. Gerçek API'de "Banned Person" OFAC SDN (örnek) listesinde takma ad eşleşmesi verir, "Ayşe Temiz" temiz döner. Viewer bağlantıyı ve formu görmez, API de 403 döner (SF-522) |
| `landing.spec.ts` | Tanıtım sayfasının giriş paragrafı geniş ekranda okunur (rengi zeminden farklı) |
| `accessibility.spec.ts` | Her sayfa, vaka ayrıntısı ve vaka açma penceresi axe ile taranır: yazı karşıtlığı, düğme ve alan adları, sayfa yapısı (WCAG 2.1 AA'nın bir programın görebildiği kısmı) |
| `graph.spec.ts` | Viewer başlıktan Ağ grafiği'ne gider. Neo4j'siz API 503 döner; sayfa "Neo4j bu ortamda çalışmıyor" der; hesap araması da 503'ü açıklar. Route ile verilen grafikte halka listelenir, halkadaki hesaba tıklayınca komşuluğu açılır (SF-520) |
| `account-payments.spec.ts` | Analist API'ye bir işlem gönderir. Viewer, Ağ grafiği sayfasında gönderen hesabı arar; Neo4j ve model olmadan da işlem "Son işlemler"de görünür. Karşı hesaba tıklayınca aynı işlem "Gelen" olarak açılır |
| `users.spec.ts` | Yönetici Kullanıcılar sayfasında analist hesabı açar ve parolasını sıfırlar; hesap giriş yapar. Hesap kapatılınca açık oturumu düşer, yeniden giriş reddedilir. Analist sayfayı kullanamaz, API de 403 döner (SF-604) |
| `chat.spec.ts` | Viewer dashboard'daki yardım asistanında "kural tabanlı, LLM kullanmaz" notunu görür. Önerilen soruya tıklayınca ve elle yazınca gerçek API'nin kural tabanlı yanıtı sohbette görünür (SF-525) |

## Test verisi

`scripts/e2e_seed.py` veriyi doğrudan veritabanına yazar:

- `users`: `e2e_admin`, `e2e_analyst` ve `e2e_viewer` hesaplarını `E2E_PASSWORD` ile oluşturur. Hesaplar zaten varsa şifre, rol ve kilit durumu sıfırlanır. Bu adım her koşunun başında çalışır (`global-setup.ts`).
- `alert --tag`: Her test kendi kural alarmını benzersiz bir etiketle oluşturur.
- `cleanup --tag`: Test bitince, başarısız olsa bile, o etiketin alarmını, vakasını, olaylarını ve hesabını (`e2e_<etiket>`) siler.

Testler başka testlerin verisine güvenmez. Seed betiği yalnız adında `e2e` geçen bir veritabanına yazar (ör. `sentinelflow_e2e`). Böylece `.env` geliştirme veritabanını gösteriyorsa `e2e_` hesapları oraya yazılmaz, koşu baştan durur.

## Yerelde çalıştırmak

API modelsiz çalışmalı. `model-state.spec.ts` bunu `/system/health` ile kontrol eder. Web'in `NEXT_PUBLIC_API_URL`'i `E2E_API_URL` ile aynı olmalı (ikisinin de varsayılanı `http://127.0.0.1:8000`).

```bash
# 1. Ayrı bir PostgreSQL
docker run -d --name sf404-pg -e POSTGRES_USER=sentinelflow -e POSTGRES_PASSWORD=sf404_local \
  -e POSTGRES_DB=sentinelflow_e2e -p 55432:5432 postgres:16-alpine

# 2. Ortam (repo kökündeki .env bu değerleri ezmemeli)
export DATABASE_URL=postgresql+psycopg2://sentinelflow:sf404_local@localhost:55432/sentinelflow_e2e
export JWT_SECRET_KEY=$(openssl rand -hex 32)
export E2E_PASSWORD=E2e-$(openssl rand -hex 12)
export SENTINELFLOW_MODEL_DIR=build/e2e/no-model

# 3. Build ve test (sentinelflow-web içinde)
npx playwright install chromium
npm run build
npm run test:e2e
```

Windows'ta (PowerShell) 2. adım:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg2://sentinelflow:sf404_local@localhost:55432/sentinelflow_e2e'
$env:JWT_SECRET_KEY = -join ((1..32) | ForEach-Object { '{0:x2}' -f (Get-Random -Maximum 256) })
$env:E2E_PASSWORD = 'E2e-' + [guid]::NewGuid().ToString('N').Substring(0, 24)
$env:SENTINELFLOW_MODEL_DIR = 'build/e2e/no-model'
```

API (`127.0.0.1:8000`) ve web (`127.0.0.1:3000`) çalışmıyorsa Playwright ikisini kendisi başlatır. Çalışıyorlarsa onları kullanır. Bu durumda açık API'nin de yukarıdaki test veritabanına bağlı olması gerekir; geliştirme API'si açıksa önce onu kapatın.

Python varsayılan olarak repo kökündeki `.venv`'den alınır (`.venv/bin/python` ya da Windows'ta `.venv/Scripts/python.exe`). Başka bir yorumlayıcı için `E2E_PYTHON` kullanın.

Başarısız testin trace'i, ekran görüntüsü ve videosu `test-results/` altında kalır:

```bash
npx playwright show-trace test-results/<test>/trace.zip
```

## CI

`ci.yml` → *E2E (Playwright)*: PostgreSQL servisi, modelsiz API (uvicorn), `npm run build` ve `next start`. JWT anahtarı ve test şifresi her koşuda yeniden üretilir. Retry yoktur, bu yüzden kararsız bir test job'u kırmızıya çevirir. Başarısız koşuda `e2e-results` artifact'ı trace, ekran görüntüsü, video, HTML raporu ve API/web loglarını içerir.
