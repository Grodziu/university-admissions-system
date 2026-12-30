# University Admissions System — Rekrutacja PK

> **Language / Język:** [Polski](README.md) · **English**

A complete university admissions platform supporting Bachelor's, Master's, and Postgraduate programs, student dormitory allocation, immutable ranking list publication, and asynchronous event auditing.

## How It Works

The system supports two deployment modes sharing the same domain core:

1. **Server Deployment (Docker Compose — recommended):**
   - `api-gateway` (WSGI) — single public entry point (routing, `X-Request-ID`, HTTP `429` edge rate limiting, `/gateway/health`, `/gateway/metrics`).
   - `admissions-core` (Django / DRF + PostgreSQL 17) — transactional core, catalog of 58 offers, web portal, `Decimal`-based scoring engine, database integrity triggers, and Apache Kafka event producer triggered via `transaction.on_commit`.
   - `web-client` — standalone client microservice with zero direct database access (communicates exclusively through `api-gateway`).
   - `notification-audit` + `audit-db` (dedicated PostgreSQL 17) — idempotent **Apache Kafka 3.9 (KRaft)** consumer persisting event projections and latency metrics (`/events/metrics`) with dead-letter queue (`DLQ`) support.
2. **Local / LAN Deployment (Windows x64):**
   - Self-contained Django + PostgreSQL 17 server run from source or packaged as a portable `RekrutacjaPK.exe` bundle.
   - **Guests, Applicants, and Admissions Committees** use the responsive web portal in any modern browser (HTML5 / HTMX / Alpine.js, no Node.js required, local static assets and offline campus maps).
   - **Administrators** use the **PySide6 (Qt)** desktop console locally on the host or remotely over LAN/HTTPS (paired via server address and pairing code).

### Core Capabilities

- **Applicant:** registration, TOTP (2FA) with one-time recovery code, personal profile and versioned documents (frozen as immutable snapshots upon submission), independent multi-program applications, dormitory request with address geocoding, academic oath and student ID preview, notifications, and direct committee messaging.
- **Admissions Committee:** verification queue for documents and fees (including batch actions), live ranking preview, atomic ranking publication and versioned corrections, CSV export of admitted candidates, dormitory allocation overview, and applicant support threads.
- **Administrator:** campaign/round/offer/account management, verified backup creation and restore (`pg_dump -Fc` + attachment archive with SHA-256 checksums), LAN/HTTPS team server control, and audit log inspection.

---

## Requirements & External Components (Not Included in Git)

This repository contains source code, migrations, public assets, Docker manifests, and technical documentation. The following external components are excluded via `.gitignore` and must be provided separately depending on your deployment mode:

| Component | When Required | Where to Get / How to Prepare |
| --- | --- | --- |
| **Docker Engine / Docker Desktop** (with Docker Compose v2) | Server deployment (Compose) | [docs.docker.com/get-docker](https://docs.docker.com/get-docker/) — base images (`python:3.13-slim`, `postgres:17-alpine`, `apache/kafka:3.9.0`) are pulled automatically during `docker compose up --build`. |
| **Tenant environment file** (`.env.tenant-<name>`) | Isolated per-university deployment | Generated automatically with random passwords and secrets via `python tools/provision_tenant.py`, or created manually from [`.env.tenant.example`](.env.tenant.example). |
| **Python 3.13+ (x64)** & packages from `requirements.txt` | Local Windows source launch / portable build | [python.org/downloads](https://www.python.org/downloads/) and `pip install -r requirements.txt` (or `requirements-lock.txt` for pinned versions). |
| **PostgreSQL 17.12 Windows x64 binaries** (`vendor/pgsql/`) | Local Windows source launch & `build_portable.py` | Download the ZIP archive from [EnterpriseDB PostgreSQL Binaries](https://www.enterprisedb.com/download-postgresql-binaries) and extract it so `vendor/pgsql/bin/`, `vendor/pgsql/lib/`, and `vendor/pgsql/share/` exist in the project root. |
| **Cloudflare Tunnel (`cloudflared.exe`)** | Optional public HTTPS tunnel in local mode | Download from [github.com/cloudflare/cloudflared/releases](https://github.com/cloudflare/cloudflared/releases) and place at `vendor/cloudflared/cloudflared.exe` or add it to your system `PATH`. |
| **SMTP Server** | Optional outbound e-mail notifications | Configured strictly via environment variables: `PK_SMTP_HOST`, `PK_SMTP_FROM`, optional `PK_SMTP_PORT` (default `587`), `PK_SMTP_SECURITY` (`starttls` or `ssl`), `PK_SMTP_USER`, `PK_SMTP_PASSWORD`. |

Runtime folders (`.venv/`, `runtime/` for local database/attachments/logs, `dist/`, `build/`) and `.env*` files are created locally on startup and remain untracked.

---

## Download & Run

### 1. Clone the Repository

```bash
git clone https://github.com/Grodziu/university-admissions-system.git
cd university-admissions-system
```

### 2. Server Deployment with Docker Compose (Recommended)

#### Single Instance (Quick Local / Staging Stack)

```bash
docker compose up --build -d
docker compose ps
```

Once all 7 services report `healthy`, the application is reachable at:
- Web Portal & API Gateway: `http://localhost:8080`
- Gateway health endpoint: `http://localhost:8080/gateway/health`

> Before deploying to production, override all default passwords and keys in `docker-compose.yml` via environment variables (or use the dedicated tenant deployment below).

#### Dedicated Isolated Production Instance (Per University / Tenant)

The `tools/provision_tenant.py` script generates strong random secrets (`PK_SECRET_KEY`, `PK_INTERNAL_EVENT_TOKEN`, separate database passwords for `pk_owner`, `pk_app`, and `pk_audit`) and writes them to `.env.tenant-<name>` (gitignored):

```bash
python tools/provision_tenant.py --tenant university_a --port 8082
docker compose -p pk-tenant-university_a --env-file .env.tenant-university_a -f docker-compose.tenant.yml up -d --build
```

To populate demo data in a fresh instance, pass `--demo` to `provision_tenant.py` (the generated demo password is stored locally in `.env.tenant-<name>`).

To stop the tenant stack:

```bash
docker compose -p pk-tenant-university_a --env-file .env.tenant-university_a -f docker-compose.tenant.yml stop
```

### 3. Local Source Launch (Windows x64)

1. Download **PostgreSQL 17.12 (Windows x64)** binaries and place `bin/`, `lib/`, and `share/` inside `vendor/pgsql/`.
2. Create a virtual environment, install dependencies, and start the application:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe start.py
```

Available launch options from source:
- `python start.py` or `Uruchom.bat` — desktop launcher (standalone local mode, LAN team server, or remote client connection).
- `python start.py --web 8000` — run the HTTP web portal server directly on port `8000`.
- `python start.py --restore "path\to\backup.zip"` — restore the PostgreSQL database and uploaded documents from a backup archive (with the server stopped) including SHA-256 verification.

#### Building the Portable Windows x64 Package (`.exe` + ZIP)

Requires `vendor/pgsql/` (and optionally `vendor/cloudflared/cloudflared.exe`):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe build_portable.py
```

The distributable package is generated under `dist/`.

---

## Testing & Verification

```powershell
# Full core & web portal regression suite on PostgreSQL 17
.\.venv\Scripts\python.exe start.py --test

# Microservices contract & Kafka event flow tests (no Docker required)
.\.venv\Scripts\python.exe tools/test_microservices.py

# Reproducible SQL optimization benchmarks (partial INCLUDE index, query rewrite, projection)
.\.venv\Scripts\python.exe start.py --benchmark
.\.venv\Scripts\python.exe start.py --benchmark-query
.\.venv\Scripts\python.exe start.py --benchmark-denormalization
```

The CI pipeline (core tests, microservice contracts, `Bandit` and `pip-audit` security scans, Compose validation, and container image builds) is configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## Repository Structure & Technical Documentation

| Path | Contents |
| --- | --- |
| `admissions/` | Domain models, PostgreSQL migrations, scoring strategies (`domain.py`), transactional use cases (`services.py`), DRF API, and Kafka producer. |
| `web/` | Responsive web portal (Django Templates + HTMX + Alpine.js) for guests, applicants, and committees. |
| `desktop/` | PySide6 (Qt) desktop console for administration and LAN server management. |
| `microservices/` | Independent services and Dockerfiles: `api-gateway`, `client-service`, `admissions-service`, `notification-audit-service`. |
| `database/` | DDL (`schema.sql`), 6NF reference model (`models/model-6nf.sql`), verification queries (`queries.sql`), SQL benchmarks (`benchmark*.py`, `benchmark_date.sql`), and DBA guides ([`database/README.md`](database/README.md), [`database/ADMINISTRACJA.md`](database/ADMINISTRACJA.md)). |
| `architecture/` | Architecture documentation, client-server and microservices guides, testing strategy, and PlantUML models ([`architecture/ARCHITEKTURA-MIKROSERWISY.md`](architecture/ARCHITEKTURA-MIKROSERWISY.md), [`architecture/KLIENT-SERWER.md`](architecture/KLIENT-SERWER.md)). |
| `tools/` | Tenant provisioning (`provision_tenant.py`), contract and smoke tests (`test_microservices.py`, `e2e_smoke.py`), and schema export scripts. |
| `THIRD-PARTY.md` | License summary for bundled third-party components. |
