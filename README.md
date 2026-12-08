# Transaction Ledger — Real-Time Digital Banking Simulation

[![Backend CI](https://github.com/kadubhumika/Transaction-Ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/kadubhumika/Transaction-Ledger/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12+-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-336791)
![Redis](https://img.shields.io/badge/Redis-Pub%2FSub%20%26%20Cache-DC382D)
![Coverage](https://img.shields.io/badge/coverage-85%25-brightgreen)

RBI Ledger is a full-stack banking simulation built around a **double-entry ledger**. It handles OTP-verified sign-in, multiple bank accounts per user, idempotent money transfers, scheduled and recurring payments, live WebSocket notifications, PDF statements and spending analytics.

The goal of the project is correctness under failure: transfers are atomic, retries are safe, the ledger is append-only, and every failure mode has a documented recovery path.

**Live demo:** https://transaction-ledger-frontend.onrender.com
**API:** https://transaction-ledger-tumx.onrender.com

> The demo runs on free-tier hosting, so the first request after a period of inactivity can take up to a minute while the service wakes up.

---

## Table of Contents

1. [Features](#features)
2. [Tech Stack](#tech-stack)
3. [Architecture](#architecture)
4. [Key Engineering Decisions](#key-engineering-decisions)
5. [Security](#security)
6. [API Overview](#api-overview)
7. [Local Setup](#local-setup)
8. [Configuration](#configuration)
9. [Testing and CI](#testing-and-ci)
10. [Failure Scenarios and Recovery](#failure-scenarios-and-recovery)
11. [Operational Checklist](#operational-checklist)
12. [Project Structure](#project-structure)
13. [Roadmap](#roadmap)
14. [Author](#author)

---

## Features

**Accounts and authentication**
- Email and password signup with strength validation (8–128 characters, upper case, lower case and a digit)
- OTP verification by email through the Brevo transactional API (5-minute expiry, rate limited)
- JWT sessions with expiry; every protected route verifies the caller owns the data it touches
- Multiple bank accounts per user (SBI, HDFC, ICICI and others) with an active-account switch

**Payments**
- Real-time transfers between users, protected by an **Idempotency-Key** so a retry can never double-spend
- Scheduled future payments executed by a background scheduler
- Recurring payments and saved beneficiaries
- Transaction PIN, fraud scoring (velocity checks) and a configurable daily transfer limit
- Wallet top-up through the ledger (no balance is ever changed outside a journal entry)

**Insights and records**
- Transaction history with filters (date, amount, type, status, search), pagination and CSV export
- Category-wise spending analytics
- Downloadable PDF account statements
- Persistent in-app notifications delivered live over WebSockets

**Reliability**
- Double-entry ledger with an hourly reconciliation job
- Structured JSON logging
- Alembic database migrations
- Automated tests and a CI quality gate

---

## Tech Stack

| Layer | Technology |
|---|---|
| API | FastAPI, Uvicorn |
| Database | PostgreSQL (Neon, serverless with connection pooling) |
| ORM and migrations | SQLAlchemy 2, Alembic |
| Cache, rate limits, OTP | Redis |
| Real-time | WebSockets with Redis Pub/Sub fan-out |
| Background jobs | APScheduler |
| Authentication | JWT (PyJWT), bcrypt, OTP |
| Email | Brevo transactional REST API v3 (HTTP, so it works where SMTP ports are blocked) |
| Documents | ReportLab (PDF) |
| Frontend | HTML, CSS and vanilla JavaScript |
| Hosting | Render (API and static site) |
| CI | GitHub Actions, pytest, pytest-cov |

---

## Architecture

### System overview

```mermaid
flowchart LR
    U[Browser<br/>HTML / CSS / JS] -->|HTTPS + JWT| API[FastAPI service<br/>Render]
    U <-->|WebSocket /ws| API

    API --> PG[(PostgreSQL<br/>Neon)]
    API --> R[(Redis)]
    API -->|HTTPS| B[Brevo<br/>email API]

    SCH[APScheduler jobs<br/>scheduled payments, reconciliation] --> PG
    SCH --> R

    R -->|Pub/Sub| API
```

Redis does three jobs: it holds OTPs and rate-limit counters, caches profile and balance reads, and fans notifications out to every worker through Pub/Sub.

### Transfer flow

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API
    participant D as PostgreSQL
    participant R as Redis
    participant W as WebSocket clients

    C->>A: POST /send-money (JWT + Idempotency-Key)
    A->>A: Authenticate, validate, fraud and limit checks
    A->>D: BEGIN, lock both accounts (ordered row locks)
    A->>D: Debit sender, credit receiver
    A->>D: Write journal batch and balanced entries
    A->>D: Store idempotency record, COMMIT
    A->>R: Invalidate caches, publish notification
    R-->>W: Notify sender and receiver
    A-->>C: Transaction successful
    Note over C,A: A retry with the same key returns the original result
```

### Money invariants

```mermaid
flowchart TD
    T[Transfer or top-up] --> J[Journal batch]
    J --> E1[Debit entry]
    J --> E2[Credit entry]
    E1 & E2 --> CHK{Total debits = total credits}
    CHK -->|yes| OK[Committed]
    CHK -->|no| RB[Rolled back]
    OK --> REC[Hourly reconciliation compares<br/>journal, bank balances and cache]
```

---

## Key Engineering Decisions

**Double-entry ledger.** Every movement of money is a balanced journal batch. The `journal_entries` and `journal_batches` tables are protected by database triggers that reject updates and deletes, so history cannot be rewritten, only corrected with new entries.

**Idempotent transfers.** `/send-money` requires an `Idempotency-Key` header. The frontend generates a key per transfer and reuses it on retry, so a timeout or double click cannot move money twice.

**Concurrency safety.** Balances change inside a single transaction using row locks and atomic updates. Scheduled payments are claimed with `FOR UPDATE SKIP LOCKED`, so a payment runs exactly once even with several workers.

**Exact money handling.** Amounts are stored as `NUMERIC(18,2)` and handled as `Decimal`, never floats. A database check constraint prevents negative balances.

**Safe failure behaviour.** Side effects such as notifications and cache updates happen after the commit and cannot undo or break a successful transfer. A scheduled payment that crashes stays `pending` and is retried on the next tick; one that fails validation is marked `failed`.

**Auditability.** An hourly reconciliation job checks that the journal balances and that bank balances and the Redis cache agree with it.

---

## Security

- Passwords hashed with bcrypt (12 rounds by default)
- Secrets (`SECRET_KEY`, `DATABASE_URL`, API keys) are read as `SecretStr` and never printed in logs or validation errors
- `SECRET_KEY` must be at least 32 characters or the app refuses to start
- JWT expiry (default 60 minutes) and per-request ownership checks on every protected endpoint
- OTP expiry, resend limits and failed-login rate limiting
- CSV export neutralises spreadsheet formula injection
- Strict CORS allow-list, configurable per environment
- Account creation never accepts a caller-chosen balance; money only enters through the audited top-up path

---

## API Overview

Interactive docs are served by FastAPI at `/docs`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/signup`, `POST /auth/login`, `POST /auth/verify-otp`, `GET /auth/me` |
| Accounts | `POST /accounts/create`, `GET /accounts/{email}`, `POST /accounts/switch`, `GET /accounts/active/{email}` |
| Money | `POST /send-money` (requires `Idempotency-Key`), `POST /add-balance` |
| Scheduling | `POST /schedule-payment`, recurring payment routes |
| History | `GET /history/{email}`, `GET /history/{email}/export` |
| Documents and insights | `GET /download-statement/{email}`, `GET /analytics/{email}` |
| Real-time | `WS /ws` (the first message must be the auth token) |

---

## Local Setup

**Prerequisites:** Python 3.12+, Docker (for PostgreSQL and Redis), Git.

```bash
# 1. Clone
git clone https://github.com/kadubhumika/Transaction-Ledger.git
cd Transaction-Ledger

# 2. Start PostgreSQL (port 5434) and Redis (port 6380)
export POSTGRES_PASSWORD=choose-a-password
docker-compose up -d

# 3. Install dependencies
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 4. Configure (see the table below), then apply migrations
alembic upgrade head

# 5. Run the API
uvicorn main:app --reload
```

**Frontend**

```bash
cd frontend
python -m http.server 5500
```

The frontend reads its API address from `BASE_URL` and `WS_BASE_URL` near the top of the script in `frontend/index.html`. Point both at `http://localhost:8000` and `ws://localhost:8000` for local development.

---

## Configuration

Create a `.env` file in the project root.

| Variable | Required | Description |
|---|---|---|
| `SECRET_KEY` | Yes | JWT signing key, at least 32 characters |
| `DATABASE_URL` | Yes | PostgreSQL connection string |
| `REDIS_URL` | No | Defaults to `redis://localhost:6380/0` |
| `BREVO_API_KEY` | For email | Brevo transactional API key |
| `BREVO_SENDER_EMAIL` | For email | A sender address verified in Brevo |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | Default 60 |
| `BCRYPT_ROUNDS` | No | Default 12 |
| `CORS_ORIGINS` | No | Comma-separated allowed origins |
| `FRAUD_ENABLED` | No | Default true |
| `FRAUD_VELOCITY_LIMIT` | No | Default 3 |
| `DAILY_TRANSFER_LIMIT` | No | Default 100000.00 |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | No | Connection pool tuning |
| `LOG_LEVEL` | No | Default INFO |

---

## Testing and CI

```bash
pytest --cov=backend --cov-report=term-missing
```

- 240+ automated tests covering atomic transfers, idempotency edge cases, concurrency and deadlock behaviour, authorization, OTP and password security, recurring payment schedule math, migrations and transaction history
- GitHub Actions runs the suite on every push and pull request and enforces a minimum of **80% coverage** (currently about 85%)

---

## Failure Scenarios and Recovery

| Failure scenario | Expected impact | Recovery strategy |
|---|---|---|
| PostgreSQL unavailable | Login and transactions fail | Restore database connectivity, then retry requests |
| Redis unavailable | OTP, caching and rate limiting are affected | Reconnect Redis and restore the cache |
| Brevo email API failure | OTP email is not delivered | Retry delivery and allow OTP resend within limits |
| Invalid or expired OTP | Authentication fails | Request a new OTP |
| JWT expired or invalid | Protected APIs reject requests | Log in again to obtain a new token |
| Duplicate transfer request | Risk of duplicate processing | The idempotency key prevents duplicate execution |
| Insufficient account balance | Transfer is rejected | Retry only after sufficient funds are available |
| Concurrent transfers | Potential balance inconsistency | Database row locks and atomic transactions |
| Ledger debit-credit mismatch | Financial records become inconsistent | Run reconciliation and investigate discrepancies |
| Scheduled payment failure | Payment stays failed or pending retry | Retry according to the configured retry policy |
| WebSocket or Redis Pub/Sub disconnect | Live notifications stop | Reconnect the listener and WebSocket clients |
| Application crash or deployment failure | API temporarily unavailable | Render restarts or redeploys the service |
| Database migration failure | New version may not start | Fix the migration and restore a verified database backup if necessary |
| PDF generation failure | Statement download unavailable | Retry generation and inspect ReportLab errors |
| Fraud or rate-limit trigger | Request temporarily blocked | Wait for the configured limit window to expire |

---

## Operational Checklist

1. **Monitor:** check Render application logs and service health.
2. **Database:** verify PostgreSQL connectivity and that a backup is available.
3. **Redis:** verify Redis connectivity and that the Pub/Sub listener is subscribed.
4. **Payments:** check idempotency records, journal entries and reconciliation results.
5. **Scheduler:** verify scheduled-payment execution and retry status.
6. **Authentication:** check OTP delivery, JWT validation and rate-limit logs.
7. **Deployment:** verify environment variables, migrations and CI checks before redeploying.

---

## Project Structure

```
.
├── main.py                 # App entry point, routers, lifespan (scheduler, Redis listener)
├── backend/
│   ├── routes / services   # HTTP layer and business logic per feature
│   ├── transfer_core.py    # Atomic transfer engine
│   ├── ledger_*.py         # Double-entry ledger and verification
│   ├── scheduler_engine.py # Scheduled payments and reconciliation jobs
│   ├── websocket_*.py      # Connection manager and Redis Pub/Sub
│   └── config.py           # Validated settings
├── alembic/versions/       # Database migrations
├── frontend/index.html     # Single-page client
├── tests/                  # pytest suite
└── .github/workflows/      # CI pipeline
```

---

## Roadmap

- Split the frontend into modules, or move to a framework
- Store notifications on the server so they arrive even when the user was offline
- Refresh tokens and httpOnly cookies in place of a token in local storage
- Metrics and alerting (Prometheus and Grafana)
- OpenAPI-generated client and contract tests

---

## Author

**Bhumika Kadu**
[GitHub](https://github.com/kadubhumika)
