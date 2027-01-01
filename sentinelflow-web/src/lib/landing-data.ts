// =============================================================================
// SentinelFlow — Landing sayfası statik veri katmanı
// =============================================================================
// Tüm metinler projenin gerçek işleviyle (circular ring, impossible travel,
// kelime listesi, LightGBM fraud modeli) uyumlu; uyarı akışı örnek veridir.
// Sayılar yalnız ölçülmüş değerlerdir (reports/ml04/report.md, docs/PERFORMANCE.md).
// =============================================================================

export const REPO_URL = "https://github.com/uzunbugra/sentinel"

// --- Hızlı erişim rengi token'ları (JS tarafında kullanım için) ---------------
export const COLORS = {
  signal: "#00e5c7",
  signalSoft: "#2de1c2",
  alarm: "#ff4d5e",
  amber: "#ffb020",
  muted: "#7d8aa0",
  line: "#1b2330",
} as const

export type Severity = "critical" | "high" | "medium"

export const SEVERITY_META: Record<
  Severity,
  { label: string; color: string; ring: string }
> = {
  critical: { label: "Critical", color: "#ff4d5e", ring: "rgba(255,77,94,0.4)" },
  high: { label: "High", color: "#ffb020", ring: "rgba(255,176,32,0.4)" },
  medium: { label: "Medium", color: "#2de1c2", ring: "rgba(45,225,194,0.4)" },
}

// =============================================================================
// 4 Tespit Motoru
// =============================================================================
export interface DetectionEngine {
  id: string
  code: string
  name: string
  tech: string
  techNote: string
  severity: Severity
  description: string
  example: string
  exampleDetail: string
}

export const ENGINES: DetectionEngine[] = [
  {
    id: "circular-ring",
    code: "RING-01",
    name: "Circular Ring",
    tech: "Neo4j",
    techNote: "Cypher graph traversal",
    severity: "critical",
    description:
      "Para akışının başladığı hesaba geri döndüğü dairesel zincirleri (A → B → C → A) graf sorgularıyla milisaniyeler içinde yakalar.",
    example: "TR12 → TR47 → TR89 → TR12",
    exampleDetail:
      "3 hesap, 3 işlem, 11 dakika, toplam ₺480.000",
  },
  {
    id: "impossible-travel",
    code: "GEO-02",
    name: "Impossible Travel",
    tech: "Redis Geo",
    techNote: "Geospatial distance",
    severity: "high",
    description:
      "Aynı kullanıcıdan peş peşe gelen iki işlem arasındaki fiziksel mesafeyi ve zamanı ölçer; insanca aşılması mümkün olmayan hızları işaretler.",
    example: "İstanbul 12:00 → Berlin 12:10",
    exampleDetail: "Gerekli hız yaklaşık 10.400 km/h, sınır 900 km/h",
  },
  {
    id: "nlp-blacklist",
    code: "KEY-03",
    name: "Kelime Listesi",
    tech: "Python",
    techNote: "Keyword matching",
    severity: "medium",
    description:
      "İşlem açıklamasında kumar, kripto, gizlilik ve aciliyet bildiren Türkçe ve İngilizce kelimeleri arar.",
    example: "\"casino odemesi acil\"",
    exampleDetail: "Bulunan kelimeler: casino, acil",
  },
  {
    id: "ml-model",
    code: "ML-04",
    name: "ML Fraud Model",
    tech: "LightGBM",
    techNote: "Supervised, SAML-D",
    severity: "high",
    description:
      "SAML-D aklama veri setiyle eğitilmiş LightGBM modeli, tutar ve hesap geçmişinden çıkarılan 15 özellikle her işleme 0–1 arası skor verir. Eşiği geçen işlem, skora en çok katkı yapan beş özellikle alarm olur.",
    example: "Skor 0.96 ≥ eşik 0.113",
    exampleDetail: "Katkılar: sender_unique_receivers_7d, log_amount, …",
  },
]

// =============================================================================
// Mimari akış adımları (scroll-triggered diyagram)
// =============================================================================
export interface FlowStep {
  id: string
  label: string
  sub: string
  kind: "source" | "stream" | "detector" | "store" | "ui"
}

export const FLOW_STEPS: FlowStep[][] = [
  [{ id: "gen", label: "Generator", sub: "Synthetic tx", kind: "source" }],
  [{ id: "kafka", label: "Kafka", sub: "Stream broker", kind: "stream" }],
  [
    { id: "ring", label: "Ring", sub: "Neo4j", kind: "detector" },
    { id: "geo", label: "Travel", sub: "Redis", kind: "detector" },
    { id: "nlp", label: "Kelime", sub: "Keywords", kind: "detector" },
    { id: "ml", label: "ML", sub: "LightGBM", kind: "detector" },
  ],
  [
    { id: "neo", label: "Neo4j", sub: "Graph DB", kind: "store" },
    { id: "redis", label: "Redis", sub: "Cache / Geo", kind: "store" },
  ],
  [{ id: "ui", label: "Dashboard", sub: "SOC console", kind: "ui" }],
]

// =============================================================================
// Performans metrikleri (count-up)
// =============================================================================
export interface Metric {
  value: number
  suffix: string
  prefix?: string
  label: string
  decimals?: number
  highlight?: boolean
}

// Kaynak: reports/ml04/report.md (kilitli test; gecikme eğitim makinesinde ölçüldü).
export const METRICS: Metric[] = [
  { value: 1.1, decimals: 1, suffix: " ms", label: "Model skoru p95 (tek işlem)", highlight: true },
  { value: 0.62, decimals: 2, suffix: "", label: "PR-AUC (kilitli test)" },
  { value: 67, suffix: "%", label: "Recall (kilitli test)", highlight: true },
  // docs/PERFORMANCE.md, normal yük, üç tekrarın medyanı.
  { value: 33.5, decimals: 1, suffix: " ms", label: "Kafka → alarm p95 (20 işlem/sn)" },
]

// =============================================================================
// Teknoloji yığını
// =============================================================================
export interface TechItem {
  name: string
  role: string
  color: string
}

export const TECH_STACK: TechItem[] = [
  { name: "Apache Kafka", role: "Event streaming", color: "#e74c3c" },
  { name: "Neo4j", role: "Graph database", color: "#018bff" },
  { name: "Redis", role: "Cache / Geo-spatial", color: "#ff4438" },
  { name: "LightGBM", role: "Fraud modeli", color: "#f89939" },
  { name: "Streamlit", role: "SOC dashboard", color: "#ff4b4b" },
  { name: "Docker", role: "Container runtime", color: "#2496ed" },
  { name: "Python", role: "Servis dili", color: "#ffd43b" },
  { name: "React / Next.js", role: "Bu site", color: "#00e5c7" },
]

// =============================================================================
// Kurulum komutları (terminal + kopyala)
// =============================================================================
export interface SetupStep {
  prompt: string
  command: string
  comment?: string
}

export const SETUP_STEPS: SetupStep[] = [
  {
    prompt: "~",
    command: "git clone https://github.com/uzunbugra/sentinel.git",
    comment: "Repoyu klonla",
  },
  {
    prompt: "~/sentinel",
    command: "cd sentinel && cp .env.example .env",
    comment: ".env içindeki üç parolayı doldur (README)",
  },
  {
    prompt: "~/sentinel",
    command: "docker compose --profile frontend --profile detector up -d",
    comment: "Site, API, detector ve altyapı ayağa kalkar",
  },
  {
    prompt: "~/sentinel",
    command: "docker compose exec api python scripts/seed_admin.py",
    comment: "İlk yönetici hesabı; parolayı ekrana yazar",
  },
  {
    prompt: "~/sentinel",
    command: "pip install -e .",
    comment: "İşlem üreticisi için Python bağımlılıkları",
  },
  {
    prompt: "~/sentinel",
    command: "sentinelflow-generate --fraud-ratio 0.05",
    comment: "Sentetik işlem akışı başlar → alarmlar düşer",
  },
]

// =============================================================================
// Sahte alert feed (canlı gösterim hissi)
// =============================================================================
export interface FauxAlert {
  id: string
  ts: string
  engine: string
  severity: Severity
  detail: string
  amount: string
}

export const FAUX_ALERTS: FauxAlert[] = [
  { id: "ALERT-7f3a2c", ts: "14:02:31.482", engine: "circular_ring", severity: "critical", detail: "TR12→TR47→TR89→TR12", amount: "₺480.000" },
  { id: "ALERT-9b1e0d", ts: "14:02:29.118", engine: "impossible_travel", severity: "high", detail: "IST→BER 10.400 km/h", amount: "₺12.400" },
  { id: "ALERT-2c8a4f", ts: "14:02:27.901", engine: "ml_model", severity: "critical", detail: "score 0.96 ≥ 0.113", amount: "₺184.500" },
  { id: "ALERT-4d6b11", ts: "14:02:25.337", engine: "blacklist_keyword", severity: "critical", detail: "casino, acil", amount: "₺7.900" },
  { id: "ALERT-1a9f3e", ts: "14:02:23.005", engine: "circular_ring", severity: "critical", detail: "4-node ring detected", amount: "₺1.2M" },
  { id: "ALERT-8e2c77", ts: "14:02:20.664", engine: "impossible_travel", severity: "high", detail: "ANK→TYO 2dk", amount: "₺33.100" },
  { id: "ALERT-5b0a19", ts: "14:02:18.221", engine: "ml_model", severity: "high", detail: "score 0.42 ≥ 0.113", amount: "₺96.250" },
  { id: "ALERT-3f7d44", ts: "14:02:15.880", engine: "blacklist_keyword", severity: "medium", detail: "kripto", amount: "₺2.100" },
  { id: "ALERT-6c1b8a", ts: "14:02:13.447", engine: "circular_ring", severity: "critical", detail: "3-node ring detected", amount: "₺58.000" },
  { id: "ALERT-0d4e2c", ts: "14:02:10.992", engine: "impossible_travel", severity: "high", detail: "IZR→IST 4dk", amount: "₺4.700" },
]

// Ek uyarılar (feed'i canlı tutmak için döngüsel ek)
export const FAUX_ALERTS_EXTRA: FauxAlert[] = [
  { id: "ALERT-a1b2c3", ts: "14:02:08.531", engine: "ml_model", severity: "critical", detail: "score 0.91 ≥ 0.113", amount: "₺142.000" },
  { id: "ALERT-d4e5f6", ts: "14:02:06.114", engine: "circular_ring", severity: "critical", detail: "5-node ring", amount: "₺870.000" },
  { id: "ALERT-g7h8i9", ts: "14:02:03.702", engine: "blacklist_keyword", severity: "medium", detail: "bitcoin", amount: "₺1.450" },
  { id: "ALERT-j1k2l3", ts: "14:02:01.288", engine: "impossible_travel", severity: "high", detail: "BER→IST 6dk", amount: "₺21.800" },
]
