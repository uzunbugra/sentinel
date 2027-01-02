# SentinelFlow Mimari Dokümantasyonu

Bu belge depodaki **gerçek** yapıyı yansıtır. Soyut hedefler değil, çalışan
bileşenler anlatılmıştır.

## 1. Sistem Mimarisi

```mermaid
flowchart LR
    subgraph Ingest["Veri Girişi"]
        GEN["sentinelflow-generate\n(sentetik üretici)"]
        HTTP["HTTP besleyiciler\n(http_gen / replay)"]
    end

    subgraph Bus["Mesajlaşma"]
        KAFKA[("Kafka\ntransactions")]
    end

    subgraph Engine["Tespit Motoru"]
        DET["processor/detector\n(Kafka tüketici + motor)"]
        GRAPH["processor/graph_engine\n(Neo4j döngü tespiti)"]
        GEO["processor/redis_geo\n(imkansız seyahat)"]
        ML["ml/serving\n(LightGBM dolandırıcılık modeli)"]
        KW["Kelime/karaliste tarayıcı"]
    end

    subgraph Store["Kalıcılık"]
        PG[("PostgreSQL\nalert / case / kullanıcı")]
        NEO[("Neo4j\n:User -[:SENT]-> :User")]
        RDS[("Redis\nkonum + geo indeksi")]
    end

    subgraph Serve["Sunum"]
        API["FastAPI :8000\nREST + WebSocket"]
        WEB["Next.js :3000\n(frontend profili)"]
        ST["Streamlit :8501\n(yerel çalışır)"]
    end

    GEN --> KAFKA
    HTTP -->|X-API-Key| API
    KAFKA --> DET
    DET --> GRAPH & GEO & ML & KW
    GRAPH --> NEO
    GEO --> RDS
    DET --> PG
    API --> PG & NEO & RDS
    WEB -->|REST/WS| API
    ST -->|REST| API
```

## 2. Modül Yapısı (gerçek)

```
src/sentinelflow/
├── api/            # FastAPI uygulaması, rotalar, şemalar, risk_scoring
├── auth/           # JWT (PyJWT), parola (passlib), rol bağımlılıkları
├── config/         # Pydantic-settings (.env) — Settings grupları
├── contracts/      # Domain Pydantic modelleri (Transaction, Alert, Case, User…)
├── database/       # SQLAlchemy async modeller + PostgreSQL oturumu, Alembic (migrate.py)
├── detectors/      # İnce CLI kabuğu (python -m sentinelflow.detectors)
├── generator/      # Sentetik işlem üretici (CLI: sentinelflow-generate)
├── ingestor/       # Kafka → API köprüsü (X-API-Key ile besler)
├── kyc/            # PEP/yaptırım listesi taraması, CDD, risk skoru
├── ml/             # SAML-D verisi, fs-1 özellikleri, eğitim, artifact, servis (ADR 0003)
├── processor/      # Ana motor: detector, graph_engine, redis_geo, alert_writer
├── repository/     # Alert/Case/Event kalıcı katman soyutlamaları
└── dashboard/      # Streamlit operasyon paneli (app.py + i18n)
```

Not: `patterns/`, `core/`, `middleware/`, `security/`, `compliance/`, `monitoring/`
gibi paketler **yoktur**; çalışan işlevler yukarıdaki `processor/`, `contracts/`,
`auth/` ve `kyc/` altında toplanmıştır. Kapsam dışı bırakılan modüller
`archive/unwired-features-20261005` etiketinde saklanır. Kullanılmayan `mlops/` paketi
(deney takibi, model registry, drift, A/B, feature store) SF-609'da kaldırıldı; son hâli
`v2.4.0` etiketindedir.

## 3. İşlem Akışı

```
İşlem olayı
  ├─ Kafka(topic=transactions) ─→ processor/detector
  │       ├─ graph_engine  → Neo4j döngüsel halka tespiti (3-5 hop, 7 gün)
  │       ├─ redis_geo     → imkansız seyahat (> 900 km/h)
  │       ├─ kelime taraması → şüpheli açıklama kalıpları
  │       └─ ml/serving    → fraud model skoru (ml_model alarmı)
  └─ POST /api/v1/transactions (doğrudan, senkron skor döner)

Detector alarmı → alert_writer → PostgreSQL(alert) → Kafka(alerts)
                → API (api/alert_stream.py) → WebSocket /ws/alerts
API alarmı      → PostgreSQL(alert) → WebSocket /ws/alerts
```

API, `alerts` konusundan yalnız alarm kimliğini alır ve veritabanındaki alarmı yayınlar; iki
yoldan gelen alarmların canlı içeriği bu yüzden aynıdır. Aynı `alert_id` ikinci kez
yayınlanmaz. Kafka yoksa API yine açılır ve arka planda bağlanmayı dener;
`KAFKA_BOOTSTRAP_SERVERS` boşsa hiç denemez.

## 4. ML Pipeline

Tek bir denetimli LightGBM modeli (ADR `docs/adr/0003-ml-pipeline-v2.md`): SAML-D
üzerinde çevrimdışı eğitilir, sürümlü artifact olarak (`model.txt`, `metadata.json`,
`SHA256SUMS`) API ingestion'ı, `risk/score` ve Kafka detector tarafından aynı şekilde
yüklenir. Özellikler `fs-1` (`ml/features`, 15 özellik, eğitim ve servis aynı kod);
alarm kanıtı model sürümü, eşik ve ilk 5 log-odds katkısını taşır
(`docs/contracts/sprint4-ml-api.md`). Model yoksa servis ayakta kalır, ML skoru
üretilmez, health `degraded` olur.

Eski ensemble (IsolationForest / XGBoost / AutoEncoder), GNN, temporal ve federated
kodu ADR 0003 kapsamı dışındadır; ML-08'de kaldırıldı (`archive/ml-legacy-s4` tag'i).
Eğitim ve servise alma kılavuzu: [`docs/ml/README.md`](ml/README.md).

## 5. Graf Analizi (Neo4j)

Kısıt ve indeksler `scripts/init_neo4j_schema.cypher` ile compose açılışında, aynıları
detector başlarken kurulur:

- Düğüm: `(:User {iban, name, city})`; `iban` tekildir
- İlişki: `(:User)-[:SENT {transaction_id, amount, currency, timestamp}]->(:User)`; `timestamp` indekslidir
- Yalnız Cypher kullanılır; APOC veya GDS eklentisi gerekmez
- Döngü tespiti: `processor/graph_engine/engine.py` içinde `detect_fraud_rings()` (saf Cypher).
  Halkada her hesap bir kez geçer ve detector yalnız yeni işlemin kapattığı halkaya alarm üretir

## 6. İzleme (Monitoring)

Compose'da `--profile monitoring` ile açılan Prometheus (`http://localhost:9090`,
`config/prometheus.yml`) iki hedefi tarar:

- **API** (`api:8000/metrics`): işlem, dolandırıcılık ve hata sayısı, açık WebSocket bağlantısı.
- **Detector** (`detector:9100/metrics`, `processor/detector/metrics.py`; yalnız compose ağından
  açılır): `sentinelflow_detector_` ile başlayan `transactions_processed_total`,
  `alerts_total{fraud_type}`, `errors_total`, `processing_seconds` (bir işlemin gecikmesi) ve
  `component_up{component}` (Neo4j, Redis, model ve veritabanı; `0`: detector şu anda onsuz çalışıyor).
  Detector, açılışta hazır olmayan Neo4j ve Redis'i 1 dakika, PostgreSQL'i yanıt verene kadar bekler;
  Neo4j ve Redis'e sonra da her 30 saniyede bir yeniden bağlanmayı dener. İkisi çalışırken koparsa da
  `component_up` `0` olur. O sırada gelen işlemler sonradan denetlenmez: Neo4j yokken ödeme grafa
  eklenmez ve halka aranmaz, Redis yokken imkânsız seyahate bakılmaz; öbür kurallar ve model çalışır.

Uyarı kuralları `config/prometheus_alerts.yml` içindedir ve Prometheus'un *Alerts* sayfasında
görünür; e-posta veya mesaj gönderen bir Alertmanager yoktur. Detector başlatılmadıysa
`DetectorDown` uyarısı beklenir.

Zengin izleme paketi (Prometheus collector, OpenTelemetry tracer, JSON logger)
şimdilik kapsam dışı bırakıldı; teker teker, çalışır halde geri eklenecek.

## 7. Güvenlik

- **JWT**: HS256, erişim token'ı 30 dk, refresh 7 gün (`auth/config.py`).
  `JWT_SECRET_KEY` tanımlı değilse uygulama **başlamayı reddeder** (sessiz varsayılan yok).
- **Roller**: `viewer` < `analyst` < `admin`; her korumalı rotada
  `auth/dependencies.py` üzerinden zorlanır.
- **Kullanıcı yönetimi**: hesapları yalnız `admin` açar, kapatır ve rolünü değiştirir
  (`services/user_service.py`); en az bir etkin admin her zaman kalır.
- **Canlı akış**: `/ws/alerts` alarmları yalnız ilk mesajında geçerli erişim token'ı gönderen
  bağlantılara yollar; token'ın süresi dolunca bağlantı kapanır (`api/websocket.py`).
- **Besleme**: `POST /api/v1/transactions` JWT veya `X-API-Key` kabul eder.
- **Secrets**: yalnızca `.env`/ortam değişkeni (bkz. `.env.example`);
  compose `:?` ile zorunlu tutar.
- **CORS**: `CORS_ORIGINS` beyaz listesi; `*` seçilirse credentials kapanır.
- **Hız sınırı** (`api/rate_limit.py`): hatalı giriş ve token yenileme istemci adresine, skorlama
  kullanıcıya göre dakikada sınırlıdır; aşınca `429` ve `Retry-After` döner. Sayaçlar API
  sürecinin belleğindedir: yeniden başlatınca sıfırlanır, birden çok API kopyasında paylaşılmaz.
- **İstemci adresi**: `X-Forwarded-For` yalnız `FORWARDED_ALLOW_IPS`'teki vekillerden okunur
  (varsayılan `127.0.0.1`; demo ve sunucu compose dosyaları özel ağları ekler). Bu ayarı,
  API portu dışarıya açıkken kullanmayın: Docker'dan geçen dış istek de özel ağdan görünür.

## 8. Dağıtım

Docker Compose servisleri (bkz. `docker-compose.yml`):
`postgres`, `zookeeper`, `kafka`, `kafka-ui`, `neo4j`, `redis`,
`redis-commander`, `prometheus` (profil: `monitoring`), `api`,
`detector` ve konuları açan `kafka-init` (profil: `detector`),
`frontend` (profil: `frontend`).

Streamlit paneli compose dışındadır: `streamlit run src/sentinelflow/dashboard/app.py`.

Kubernetes manifestleri henüz depoda yoktur; CI'ın ürettiği `ghcr.io` imajı
böyle bir dağıtım için hazırlandı.

## 9. Ölçümler

ML ölçümleri (model metrikleri, artifact boyutu, çıkarım gecikmesi) için bkz.
[`docs/ml/README.md`](ml/README.md) §6 ve `reports/ml04/report.md`. Uçtan uca gecikme ve
Kafka verimi `scripts/benchmark.py` ile ölçülür: [`docs/PERFORMANCE.md`](PERFORMANCE.md),
sonuçlar `reports/performance/`.
Bu belgeye sabit sayı kopyalamaktan kaçınılır; ölçümler tekrar üretilebilir
script'lerle belgelenir.