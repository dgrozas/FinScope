# FinScope — Multi-Cloud Cost Intelligence Platform

> **Analyze, forecast, and optimize your cloud spend across AWS, Azure, and GCP — from a single dashboard.**

[![CI](https://github.com/yourusername/finscope/actions/workflows/ci.yml/badge.svg)](https://github.com/yourusername/finscope/actions)
[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111-green.svg)](https://fastapi.tiangolo.com)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## What is FinScope?

FinScope is a self-hosted **FinOps platform** that gives engineering and finance teams unified visibility into cloud costs across providers. It ingests billing data from AWS, Azure, and GCP, normalizes it into a single data model, and provides actionable intelligence: anomaly detection, ML-powered forecasting, rightsizing recommendations, and tagging compliance scoring.

Built as a demonstration of production-grade data engineering and cloud cost management skills — the problem domain that consultancies like Accenture, Capgemini, and NTT actively sell to enterprise clients.

---

## Features

| Module | Description |
|--------|-------------|
| **Multi-Cloud Ingestion** | Native connectors for AWS Cost Explorer, Azure Cost Management, GCP BigQuery billing export |
| **Cost Dashboard** | Daily/monthly breakdown by provider, service, region, and team tag |
| **Anomaly Detection** | Rolling Z-Score + IQR algorithm flags unusual spend spikes in real time |
| **Forecasting** | Meta's Prophet model predicts spend for next 30/60/90 days with 80% confidence intervals |
| **Recommendations** | Rightsizing, Reserved Instance, idle resource, and storage class optimization suggestions |
| **Tagging Compliance** | Scores tag coverage against required policies; identifies unallocated spend |
| **Budget Alerts** | Configurable thresholds (50/80/100%) with webhook + email notifications |
| **Cost Allocation** | Chargeback-ready reports by team/cost-center based on resource tags |
| **PDF/CSV Reports** | Executive-ready monthly report and raw data export |
| **Multi-Tenant Auth** | JWT + bcrypt, role-based access (admin/viewer), data isolation per organization |

---

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│              Frontend — Vanilla JS + Chart.js                 │
│         Dark mode dashboard · 7 views · Responsive            │
└──────────────────┬───────────────────────────────────────────┘
                   │ REST API
┌──────────────────▼───────────────────────────────────────────┐
│                 FastAPI (Python 3.11)                         │
│   Async · Pydantic v2 · JWT Auth · 8 endpoint groups         │
└──────────┬────────────────────────────────┬──────────────────┘
           │                                │
┌──────────▼──────────┐          ┌──────────▼──────────────┐
│   Celery + Redis     │          │  Analytics Engine        │
│  Nightly ingestion   │          │  pandas + DuckDB         │
│  Anomaly detection   │          │  Prophet (forecasting)   │
│  Budget checks       │          │  scikit-learn            │
└──────────┬──────────┘          └──────────┬───────────────┘
           │                                │
┌──────────▼────────────────────────────────▼───────────────┐
│                   PostgreSQL                               │
│   cost_records (time-series) · budgets · alerts · recs    │
│   JSONB tags · GIN indexes · UPSERT-safe ingestion        │
└──────────┬─────────────┬────────────────┬─────────────────┘
           │             │                │
    ┌──────▼──┐   ┌──────▼──┐    ┌───────▼──┐
    │  AWS    │   │  Azure  │    │   GCP    │
    │ boto3   │   │  mgmt   │    │ BigQuery │
    └─────────┘   └─────────┘    └──────────┘
```

### Key Technical Decisions

**Why DuckDB for analytics?** Analytical queries (GROUP BY date, service, region) are expensive on the transactional PostgreSQL database. DuckDB runs in-process as an embedded engine and handles OLAP queries over pandas DataFrames 10-50x faster than PostgreSQL for this workload — without adding infrastructure.

**Why Prophet for forecasting?** Cloud spend has strong weekly seasonality (weekends cost less due to lower compute demand) and non-linear growth trends. Prophet handles both natively, is robust to missing data, and produces calibrated uncertainty intervals — critical for budget planning. ARIMA would require manual stationarity testing; Prophet is production-ready out of the box.

**Why Z-Score + IQR hybrid for anomaly detection?** Cloud cost distributions are right-skewed (many small costs, few large ones). Pure Z-score performs poorly on skewed data. IQR alone misses gradual trend shifts. The hybrid catches real anomalies while suppressing false positives: the Z-score detects deviation from the rolling baseline, and IQR validates the point is a true outlier in the historical distribution.

**Why JSONB for tags?** Cloud provider tagging schemas vary wildly and change frequently (new tag keys get added without schema migrations). JSONB with a GIN index allows flexible querying without schema changes while maintaining query performance.

**Why Celery Beat for scheduling?** API responsiveness is critical for dashboards. Ingestion, anomaly detection, and recommendation generation are long-running operations that would block request threads. Celery separates these into background workers with proper retry logic, task timeouts, and failure isolation.

---

## Getting Started

### Prerequisites
- Docker and Docker Compose
- Python 3.11+ (for local development)

### Quick Start (Docker)

```bash
git clone https://github.com/yourusername/finscope
cd finscope

# Copy environment config
cp .env.example .env

# Start all services (API, Worker, Beat, DB, Redis)
docker compose up -d

# Wait ~30 seconds for demo data seeding, then open:
open http://localhost:8000
```

**Demo credentials:**
- Email: `admin@demo.finscope.io`
- Password: `Demo1234!`

The app seeds 6 months of realistic mock data automatically on first startup.

### API Documentation

Interactive API docs (Swagger UI): `http://localhost:8000/api/docs`

### Connecting Real Cloud Accounts

By default `USE_MOCK_DATA=true` in `.env`. To use real cloud APIs:

1. Set `USE_MOCK_DATA=false`
2. Add cloud credentials to `.env`:

```bash
# AWS (requires Cost Explorer enabled + ce:GetCostAndUsage permission)
AWS_ACCESS_KEY_ID=your-key
AWS_SECRET_ACCESS_KEY=your-secret

# Azure (requires Cost Management Reader role on subscription)
AZURE_TENANT_ID=...
AZURE_CLIENT_ID=...
AZURE_CLIENT_SECRET=...
AZURE_SUBSCRIPTION_ID=...

# GCP (requires billing export to BigQuery + BigQuery Data Viewer role)
GCP_PROJECT_ID=...
GCP_SERVICE_ACCOUNT_JSON=/path/to/key.json
```

---

## Project Structure

```
finscope/
├── app/
│   ├── main.py                # FastAPI app + startup lifecycle
│   ├── database.py            # Async SQLAlchemy engine + session
│   ├── core/
│   │   ├── config.py          # Settings via pydantic-settings
│   │   └── security.py        # JWT + bcrypt utilities
│   ├── models/                # SQLAlchemy ORM models
│   ├── schemas/               # Pydantic v2 request/response schemas
│   ├── api/v1/               # FastAPI route handlers
│   ├── connectors/            # Cloud provider connectors (AWS/Azure/GCP/Mock)
│   ├── analytics/             # Business logic engines
│   │   ├── cost_engine.py     # Cost aggregation with DuckDB
│   │   ├── anomaly.py         # Z-Score + IQR anomaly detection
│   │   ├── forecast.py        # Prophet forecasting engine
│   │   ├── recommendations.py # Cost optimization rules engine
│   │   ├── tagging.py         # Tag compliance scorer
│   │   ├── budget_checker.py  # Budget threshold monitoring
│   │   ├── normalizer.py      # ETL: CostDataPoint → CostRecord
│   │   └── report_generator.py# PDF + CSV export
│   └── workers/               # Celery tasks + Beat scheduler
├── frontend/                  # Vanilla JS dashboard
│   ├── index.html
│   └── assets/
│       ├── css/main.css       # Full dark theme design system
│       └── js/
│           ├── api.js         # API client with JWT handling
│           ├── utils.js       # Formatting + UI helpers
│           └── app.js         # Router + page renderers + Chart.js
├── tests/
│   ├── unit/                  # Algorithm-level tests
│   └── integration/           # API endpoint tests
├── alembic/                   # Database migrations
├── docker-compose.yml
├── Dockerfile
└── requirements.txt
```

---

## Running Tests

```bash
# Install test dependencies
pip install -r requirements.txt aiosqlite pytest-asyncio

# Unit tests (no database required)
pytest tests/unit/ -v

# Integration tests (uses SQLite in-memory)
pytest tests/integration/ -v

# All tests with coverage
pytest --cov=app tests/ --cov-report=html
```

---

## FinOps Domain Context

This project targets the **FinOps** discipline — the practice of bringing financial accountability to cloud spending. Key concepts implemented:

- **Cost Allocation**: Distributing cloud costs to teams/projects via tags for internal chargebacks
- **Rightsizing**: Matching resource capacity to actual utilization
- **Reserved Instance optimization**: Switching variable workloads to committed-use discounts
- **Tagging governance**: Enforcing tag policies that enable accurate cost attribution
- **Anomaly detection**: Catching billing surprises before they become business problems

These are the exact workstreams that cloud consulting practices (Accenture Cloud Business, Capgemini Cloud CoE, NTT DATA) sell as managed services to enterprise clients.

---

## Tech Stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| API | FastAPI 0.111 | Async, typed, auto-docs |
| Validation | Pydantic v2 | Performance + strict typing |
| ORM | SQLAlchemy 2.0 async | Modern async patterns |
| Database | PostgreSQL 16 | JSONB, GIN indexes, reliability |
| Migrations | Alembic | Production-safe schema evolution |
| Queue | Celery + Redis | Reliable background processing |
| Analytics | pandas + DuckDB | OLAP queries without infrastructure |
| Forecasting | Prophet | Handles seasonality + uncertainty |
| Auth | JWT + bcrypt | Industry standard |
| Cloud SDKs | boto3, azure-mgmt, google-cloud | Official provider clients |
| Reports | ReportLab | Programmatic PDF generation |
| Frontend | Vanilla JS + Chart.js | Zero build step, full control |
| CI | GitHub Actions | Lint + test + Docker build |

---

## License

MIT © 2024
