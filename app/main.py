"""
FinScope — Multi-Cloud Cost Intelligence Platform
FastAPI application entry point.

Startup sequence:
1. Load settings from .env
2. Create DB tables (dev) or run Alembic (prod)
3. Seed demo data if USE_MOCK_DATA=true and no data exists
4. Register all API routers under /api/v1
5. Serve static frontend from /frontend
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.api.v1 import api_router
from app.core.config import get_settings
from app.database import create_all_tables

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup/shutdown logic."""
    logger.info("FinScope starting up (env=%s, mock=%s)", settings.app_env, settings.use_mock_data)

    # Create tables in development (production uses Alembic migrations)
    if not settings.is_production:
        await create_all_tables()
        await _seed_demo_data()

    logger.info("FinScope ready.")
    yield
    logger.info("FinScope shutting down.")


app = FastAPI(
    title="FinScope API",
    description=(
        "Multi-cloud cost intelligence platform. "
        "Analyze, forecast, and optimize cloud spend across AWS, Azure, and GCP."
    ),
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    lifespan=lifespan,
)

# CORS — tighten origins in production
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if not settings.is_production else ["https://app.finscope.io"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routes
app.include_router(api_router, prefix="/api/v1")

# Serve static frontend files
try:
    app.mount("/static", StaticFiles(directory="frontend/assets"), name="static")
except Exception:
    logger.warning("Frontend static files not found — API-only mode")


@app.get("/health")
async def health_check() -> dict:
    return {"status": "healthy", "version": "1.0.0", "env": settings.app_env}


@app.get("/", include_in_schema=False)
@app.get("/{path:path}", include_in_schema=False)
async def serve_spa(path: str = "") -> FileResponse:
    """Serve the SPA for all non-API routes (client-side routing)."""
    return FileResponse("frontend/index.html")


async def _seed_demo_data() -> None:
    """
    Seed a demo organization + admin user + 3 cloud accounts + 6 months of mock data.
    Skips if data already exists.
    """
    from app.database import AsyncSessionFactory
    from app.models.organization import Organization
    from sqlalchemy import select

    async with AsyncSessionFactory() as db:
        result = await db.execute(select(Organization).limit(1))
        if result.scalar_one_or_none():
            logger.info("Demo data already seeded — skipping.")
            return

    logger.info("Seeding demo data...")
    from app.core.security import hash_password
    from app.database import AsyncSessionFactory
    from app.models.cloud_account import CloudAccount, CloudProvider
    from app.models.organization import Organization
    from app.models.user import User, UserRole
    from app.connectors.mock import MockConnector
    from app.analytics.normalizer import CostNormalizer
    from datetime import date, timedelta

    async with AsyncSessionFactory() as db:
        # Create demo org
        org = Organization(name="Acme Corp Demo", slug="acme-demo")
        db.add(org)
        await db.flush()

        # Create admin user
        user = User(
            org_id=org.id,
            email="admin@demo.finscope.io",
            full_name="Demo Admin",
            hashed_password=hash_password("Demo1234!"),
            role=UserRole.ADMIN,
        )
        db.add(user)

        # Create viewer user
        viewer = User(
            org_id=org.id,
            email="viewer@demo.finscope.io",
            full_name="Demo Viewer",
            hashed_password=hash_password("Demo1234!"),
            role=UserRole.VIEWER,
        )
        db.add(viewer)

        # Create cloud accounts (one per provider)
        aws_account = CloudAccount(org_id=org.id, name="AWS Production", provider=CloudProvider.AWS)
        azure_account = CloudAccount(org_id=org.id, name="Azure European", provider=CloudProvider.AZURE)
        gcp_account = CloudAccount(org_id=org.id, name="GCP Data Platform", provider=CloudProvider.GCP)

        for account in [aws_account, azure_account, gcp_account]:
            db.add(account)
        await db.flush()

        # Generate 6 months of mock cost data
        end_date = date.today() - timedelta(days=1)
        start_date = end_date - timedelta(days=settings.mock_data_months * 30)

        for account, provider in [
            (aws_account, "aws"),
            (azure_account, "azure"),
            (gcp_account, "gcp"),
        ]:
            connector = MockConnector(provider=provider)
            data_points = await connector.fetch_costs(start_date, end_date)
            normalizer = CostNormalizer(db, org.id, account.id)
            count = await normalizer.process(data_points)
            logger.info("Seeded %d records for %s account", count, provider)

        await db.commit()

    logger.info(
        "Demo data seeded. Login: admin@demo.finscope.io / Demo1234!"
    )
