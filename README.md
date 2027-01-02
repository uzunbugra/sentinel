# SentinelFlow 🛡️⚡

<div align="center">

**Real-Time Financial Fraud Detection & Anti-Money Laundering (AML) Platform**

*Graduation Project (Bitirme Projesi)*

`Python 3.10–3.12` · `FastAPI` · `Next.js 16` · `Apache Kafka` · `Neo4j` · `Redis` · `PostgreSQL` · `Docker`

[Architecture](#-architecture) • [Features](#-key-features) • [Detection Engines](#-fraud-detection-engines) • [Tech Stack](#-technology-stack) • [Quick Start](#-quick-start) • [API Reference](#-api-reference) • [Documentation](#-project-structure)

</div>

---

## 📋 Overview

**SentinelFlow** is a graduation project: a real-time financial fraud detection and AML platform that analyzes streaming transactions and gives analysts an alert-to-case investigation workflow. It covers multi-layer fraud vectors including:

- 🔄 **Money Laundering Rings (AML)**: Circular fund flow detection ($A \rightarrow B \rightarrow C \rightarrow A$) using graph algorithms.
- ✈️ **Impossible Travel Anomalies**: Geo-spatial velocity validation across consecutive card/transfer events via Redis Geo.
- 🤖 **ML Fraud Scoring**: One LightGBM model trained offline on the SAML-D AML dataset, served by the API and the Kafka detector, with the top 5 feature contributions on every alert ([ML guide](docs/ml/README.md)).
- 📋 **KYC & Sanctions Screening**: Name screening against a small built-in sample list in the style of the OFAC, EU, UN and PEP lists. The real lists are not included.

---

## 🏗️ Architecture

```mermaid
flowchart TB
    subgraph Sources["1. Transactions"]
        GEN["Synthetic Data Generator\n(sentinelflow-generate)"]
        CLIENT["Web Demo Form / API Clients"]
        KAFKA["Apache Kafka\n(topics: transactions, alerts)"]
        GEN --> KAFKA
    end

    subgraph Detector["2. Detector Service (reads Kafka)"]
        GRAPH["Neo4j Engine\n(Money Rings)"]
        GEO["Redis Geo Engine\n(Impossible Travel)"]
        NLP["Keyword Blacklist"]
        ML["Fraud Model\n(LightGBM, top 5 contributions)"]
    end

    subgraph Storage["3. Storage"]
        PG[("PostgreSQL\n(Users, Alerts, Cases, Account History)")]
        NEO[("Neo4j\n(Transaction Graph)")]
        REDIS[("Redis\n(Last Location of an Account)")]
    end

    subgraph Presentation["4. API & Interfaces"]
        FASTAPI["FastAPI REST & WebSocket Server\n(Port 8000, scores with the same model)"]
        NEXT["Next.js 16 Web Application\n(Analyst Dashboard)"]
        STREAMLIT["Streamlit Operations Hub\n(Port 8501)"]
    end

    KAFKA -->|transactions| Detector
    Detector -->|alerts| KAFKA
    Detector --> PG
    GRAPH <--> NEO
    GEO <--> REDIS
    CLIENT --> FASTAPI
    KAFKA -->|alerts| FASTAPI
    KAFKA -->|alerts| STREAMLIT
    PG <--> FASTAPI
    NEO --> FASTAPI
    FASTAPI <-->|REST / WS| NEXT
```

---

## ✨ Key Features

### 🚀 Performance & Scalability
- **Fast model inference**: single-transaction LightGBM predict + contributions p95 1.1 ms (locked-test report, training machine). End-to-end latency and Kafka throughput are measured with `scripts/benchmark.py`; see [docs/PERFORMANCE.md](docs/PERFORMANCE.md) and the results in [reports/performance/](reports/performance/).
- **Streaming ingestion**: Apache Kafka topic consumed by the detector; API ingestion for direct clients.
- **Responsive API**: database and model work runs in worker threads, so a slow query does not stop other requests or the WebSocket feed.

### 🛡️ Multi-Layer Security & AML Compliance
- **PEP & Sanctions Screening**: exact, alias and fuzzy name matches with a confidence, against the sample list.
- **Role-Based Access Control (RBAC)**: JWT authentication with role enforcement on every data route (`viewer` = read-only, `analyst` = investigate, `admin` = manage). Transaction ingestion additionally supports `X-API-Key` for service accounts.

### 📊 Explainable ML & Model Pipeline
- **Feature contributions**: every `ml_model` alert carries the model version and the top 5 LightGBM contributions (log-odds).
- **Reproducible training**: versioned dataset, time split with a locked test set opened once, logistic-regression baseline, checksummed model artifact with a model card.
- **CI quality gate**: the ML Pipeline workflow fails when the published model's report misses the ADR 0003 targets and runs the full training chain on synthetic data.

---

## 🔍 Fraud Detection Engines

| Engine | Technology | Detection Strategy | Severity |
| :--- | :--- | :--- | :--- |
| **Circular Money Ring** | Neo4j Graph DB | Scans transaction topology for directed cyclic paths ($N$-hop loops) within 7-day windows (3 to 5 transfers). | 🔴 **CRITICAL** |
| **Impossible Travel** | Redis GeoSpatial | Computes geographical distance & velocity between sequential card/transfer events. Flags $>900\text{ km/h}$. | 🟠 **HIGH** |
| **Keyword Blacklist** | Keyword list | Looks for Turkish and English keywords in the transaction description (gambling, crypto, anonymity, urgency). | 🟡 **MEDIUM** – 🔴 **CRITICAL** |
| **Fraud Model** | LightGBM (`fs-1`, 15 features) | Scores each transaction against the account history before it; alerts at the validation-chosen threshold (test PR-AUC 0.615, recall 0.667, precision 0.246). | 🟠 **HIGH** – 🔴 **CRITICAL** (score ≥ 0.85) |

---

## 💻 Technology Stack

### Backend & Core Logic
- **Language**: Python 3.10+ (CI matrix: 3.10 / 3.11 / 3.12)
- **API Framework**: FastAPI, Pydantic v2, Uvicorn
- **ORM & Database**: SQLAlchemy 2.0 (psycopg2), Alembic, PostgreSQL 16
- **Cache & Key-Value**: Redis 7.2

### Machine Learning & Data Science
- **Fraud model**: one LightGBM binary classifier on the `fs-1` feature set, trained offline on SAML-D and served by the API and the Kafka detector (ADR `docs/adr/0003-ml-pipeline-v2.md`)
- **Baseline & metrics**: scikit-learn (logistic regression baseline, PR-AUC)
- **Explainability**: LightGBM per-feature contributions (log-odds), top 5 per alert

### Streaming & Graph Storage
- **Message Broker**: Apache Kafka 3.5 (Confluent Platform 7.5.0) + Zookeeper
- **Graph Database**: Neo4j 5.15 Community (Cypher Query Language)

### Frontend & Dashboards
- **Web App**: Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS, Lucide Icons
- **SOC Analyst Hub**: Streamlit 1.30+

---

## ⚡ Quick Start

### Prerequisites
- Docker with Docker Compose v2.24 or newer
- Python 3.10+ and Node.js 22.12+ (22.x) *(only for local development, step 4)*

---

### 1. Clone & Set Up Environment

```bash
git clone https://github.com/uzunbugra/sentinel.git
cd sentinel

# Copy environment configuration
cp .env.example .env
```

> ⚠️ **Required secrets (fail-fast):** before starting anything, give these three a value in
> `.env`, each its own (generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`):
> `POSTGRES_PASSWORD`, `NEO4J_PASSWORD`, `JWT_SECRET_KEY`.
> Without them the app, detector and `docker compose` refuse to start by design.

---

### 2. Start the Platform (Docker)

```bash
docker compose --profile frontend --profile detector up -d

# First admin account; prints its password
docker compose exec api python scripts/seed_admin.py
```

Open `http://localhost:3000` and sign in as `admin`. `docker compose ps` lists the containers:

| Service | Host Port | Description |
| :--- | :--- | :--- |
| **FastAPI Backend** | `8000` | REST API, WebSockets, OpenAPI docs (`/docs`) |
| **Next.js Web Portal** | `3000` | Modern Frontend Application (`--profile frontend`) |
| **PostgreSQL** | `5432` | Users, alerts, cases, audit events, account history |
| **Kafka Broker** | `9092` | Event Streaming Bus |
| **Kafka UI** | `8080` | Web UI for Topic & Message Inspection |
| **Neo4j Graph DB** | `7474` (HTTP), `7687` (Bolt) | Graph Database Browser |
| **Redis Server** | `6379` | GeoSpatial Indexing & Caching |
| **Redis Commander** | `8081` | Web UI for Redis Key Exploration |
| **Prometheus** | `9090` | Operational metrics & alert rules (`--profile monitoring`) |

> **Streamlit Operations Hub** runs outside compose:
> `streamlit run src/sentinelflow/dashboard/app.py` (port 8501).

---

### 3. Send Synthetic Transactions

```bash
docker compose run --rm --no-deps detector python -m sentinelflow.generator.main --no-dashboard -b 50 -m 4 -f 0.1 -k kafka:29092 -t transactions
```

The alerts of these 200 transactions appear on the dashboard within seconds. Alerts of the fraud
model need its artifact, which is not in the repository ([ML guide](docs/ml/README.md)).

---

### 4. Local Development

Stop the containers of the services that you run yourself, they use the same ports and Kafka group:

```bash
docker compose stop api detector frontend

# Create and activate virtual environment
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate

# Install package in editable mode with development dependencies
pip install -e ".[dev]"

# Create or upgrade the database schema (the API also does this when it starts)
python -m sentinelflow.database.migrate

# First admin, if step 2 did not create it (SEED_ADMIN_PASSWORD sets the password)
python scripts/seed_admin.py
```

Each service runs in its own terminal:

#### A. Synthetic Transaction Generator
Generate live streaming financial transactions with custom fraud ratios:
```bash
sentinelflow-generate --batch-size 50 --delay 0.5 --fraud-ratio 0.1
```

#### B. Real-Time Fraud Detector Service
```bash
python -m sentinelflow.processor.detector
```

#### C. FastAPI REST & WebSocket Server
```bash
uvicorn sentinelflow.api.app:app --host 0.0.0.0 --port 8000 --reload
```

#### D. Web Dashboard
```bash
cd sentinelflow-web
npm ci
npm run dev
```

#### E. Streamlit Operations Dashboard
```bash
streamlit run src/sentinelflow/dashboard/app.py
```

---

### 5. Share a Live Demo (Tailscale Funnel)

To let reviewers open the app from their own devices, run the Docker Compose stack on
your computer and share it through a temporary Tailscale Funnel HTTPS address:

```powershell
.\scripts\funnel.ps1          # start the stack and print https://<machine>.<tailnet>.ts.net
.\scripts\funnel.ps1 -Stop    # turn the public address off
```

All container ports bind to `127.0.0.1`; only the local proxy on port 8088 is shared.
See [docs/DEMO_TAILSCALE.md](docs/DEMO_TAILSCALE.md).

---

## 📡 API Reference

Interactive API Swagger documentation is available at `http://localhost:8000/docs`.

### Primary Endpoints

| Method | Endpoint | Description | Auth Required |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/transactions` | Submit a transaction for fraud analysis (JWT or `X-API-Key`) | 🔒 |
| `POST` | `/api/v1/auth/login` | Authenticate user & receive JWT access token | ❌ |
| `GET` | `/api/v1/alerts` | List detected fraud alerts with filtering options (viewer+) | 🔒 |
| `GET` | `/api/v1/alerts/{alert_id}` | Retrieve detailed alert information with its evidence (viewer+) | 🔒 |
| `POST` | `/api/v1/alerts/{alert_id}/dismiss` | Dismiss an alert as false positive (analyst+) | 🔒 |
| `POST` | `/api/v1/cases` | Create a case from alerts in one transaction (analyst+) | 🔒 |
| `PATCH` | `/api/v1/cases/{case_id}` | Change status / priority / assignment, add notes (analyst+) | 🔒 |
| `POST` | `/api/v1/cases/{case_id}/alerts` | Link an alert to an open case (analyst+) | 🔒 |
| `GET` | `/api/v1/cases/{case_id}/events` | Case audit timeline (viewer+) | 🔒 |
| `GET` | `/api/v1/graph/rings` | Query graph database for money laundering rings (viewer+) | 🔒 |
| `GET` | `/api/v1/graph/data` | Transaction network graph data for visualization (viewer+) | 🔒 |
| `POST` | `/api/v1/kyc/screen` | Perform PEP & Sanctions screening on a customer (analyst+) | 🔒 |
| `POST` | `/api/v1/risk/score` | Score a transaction with the fraud model without saving it (analyst+) | 🔒 |
| `GET` `POST` | `/api/v1/users` | List and open user accounts (admin) | 🔒 |
| `GET` | `/metrics` | Prometheus operational & detection metrics | ❌ |

---

## 🧪 Testing & Quality Assurance

SentinelFlow includes an automated test suite of **650+ backend tests** (unit, API/RBAC, case workflow, ML validation; PostgreSQL, Redis and Neo4j tests run when the service is there), a **Vitest + Testing Library** frontend suite in `sentinelflow-web` (`npm test`) and **Playwright** browser tests ([e2e/README.md](sentinelflow-web/e2e/README.md)).

```bash
# Run complete test suite with coverage
pytest --cov=src/sentinelflow --cov-report=term-missing

# Run specific test suites
pytest tests/test_api.py        # API Endpoints
pytest tests/test_api_auth.py   # JWT Auth, RBAC & KYC/CORS tests
pytest tests/test_ml_*.py       # Features, training, artifact, serving, detector
pytest tests/test_kyc.py        # KYC Screening
```

### Code Quality Tools
```bash
# Format code with Black
black src/ tests/

# Lint with Ruff
ruff check src/ tests/

# Type check with MyPy
mypy src/
```

---

## 📂 Project Structure

```
sentinel/
├── .github/workflows/         # CI/CD & Automated ML Pipeline
├── data/                      # Sample Datasets & Benchmark Files (gitignored, generated)
├── docker-compose.yml         # Container Infrastructure Configuration
├── Dockerfile                 # SentinelFlow Microservice Container Image
├── models/                    # Serialized Machine Learning Models (gitignored, generated)
├── pyproject.toml             # Project Metadata & Python Dependencies
├── README.md                  # Project Documentation
├── scripts/                   # Utility, Training & Seeding Scripts
│   ├── seed_admin.py          # Admin User Initializer
│   └── init_neo4j_schema.cypher # Neo4j Graph Schema Initialization
│
├── sentinelflow-web/          # Next.js 16 Frontend Web Application
│   ├── src/app/               # App Router Pages (Dashboard, Alerts, Cases, Graph, KYC, Users, ...)
│   ├── src/components/        # UI Components & Interactive Charts
│   └── package.json           # Frontend Dependencies
│
├── src/sentinelflow/          # Core Python Source Package
│   ├── api/                   # FastAPI Backend Application & Routes (incl. KYC)
│   ├── auth/                  # JWT Authentication & Password Utilities
│   ├── config/                # Pydantic Settings & Environment Loaders
│   ├── contracts/             # Pydantic Schemas & Data Contracts
│   ├── database/              # PostgreSQL Connection & ORM Models
│   ├── generator/             # Transaction Generator Engine
│   ├── ingestor/              # Optional Bridge from Kafka to the API
│   ├── kyc/                   # PEP & Sanctions Screening Engine
│   ├── ml/                    # SAML-D dataset, fs-1 features, training, model serving
│   ├── processor/             # Main Fraud Detector Engine (Neo4j, Redis, ML)
│   └── dashboard/             # Streamlit Analyst Dashboard
│
└── tests/                     # Backend test suite (pytest)
```

---

## ⚙️ Environment Configuration

Key configuration parameters (set in `.env`):

| Variable | Description | Default |
| :--- | :--- | :--- |
| `POSTGRES_HOST` | PostgreSQL host | `localhost` |
| `POSTGRES_DB` | Database name | `sentinelflow` |
| `KAFKA_BOOTSTRAP_SERVERS` | Kafka cluster address | `localhost:9092` |
| `KAFKA_TOPIC_TRANSACTIONS` | Streaming transaction topic | `transactions` |
| `KAFKA_TOPIC_ALERTS` | Generated alert topic | `alerts` |
| `NEO4J_URI` | Neo4j Bolt URL | `bolt://localhost:7687` |
| `NEO4J_USER` | Neo4j database user | `neo4j` |
| `REDIS_HOST` | Redis cache host | `localhost` |
| `IMPOSSIBLE_TRAVEL_MAX_SPEED_KMH` | Max travel speed threshold ($km/h$) | `900` |
| `IMPOSSIBLE_TRAVEL_MIN_DISTANCE_KM` | Closer cities raise no travel alert ($km$) | `150` |
| `CIRCULAR_TRANSACTION_MIN_DEPTH` | Minimum money ring cycle length | `3` |
| `JWT_SECRET_KEY` | Secret key for auth tokens | *Configurable* |

---

## 👥 Team Workflow

This project is developed by a two-person team. Read `CONTRIBUTING.md` before your
first PR; the current sprint plan is in `docs/SPRINT3_PLAN.md`.

- **Branching**: `feature/*` → PR → `develop` → release PR → `main` (both protected, CI-gated)
- **Reviews**: every PR is reviewed by the other team member
- **API contract**: FastAPI OpenAPI is the single source of truth — after changing routes run
  `python scripts/export_openapi.py` and commit `sentinelflow-web/src/lib/api-schema.ts`;
  CI fails on stale schemas
- **Quality gates**: black + ruff + mypy (pre-commit), pytest with coverage floor,
  `tsc --noEmit` + ESLint + Next build for the frontend
- **Decisions**: architectural choices are recorded in `docs/adr/`
- **Releases**: documented in `CHANGELOG.md` (Conventional Commits required)

---

## 📜 License

This project is licensed under the **MIT License**. See the `LICENSE` file for details.

---

<div align="center">

**Graduation Project** — Buğra Uzun · Yusuf Eren Bozkurt · Alper Tekin

*SentinelFlow — Safeguarding Financial Systems with Real-Time Intelligence.*

</div>
