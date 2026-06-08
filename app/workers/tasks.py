"""
Celery tasks for background processing.
All tasks are idempotent and safe to retry.
"""
import asyncio
import logging
import uuid
from datetime import date, timedelta, timezone, datetime

from celery import shared_task
from sqlalchemy import select

from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def run_async(coro):
    """Helper to run async code inside synchronous Celery tasks."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(name="app.workers.tasks.ingest_account", bind=True, max_retries=3)
def ingest_account(self, account_id: str, days_back: int = 3) -> dict:
    """
    Ingest cost data for a single cloud account.
    Default: last 3 days (Cost Explorer has ~1 day lag, we overlap to catch updates).
    """
    async def _run():
        from app.database import AsyncSessionFactory
        from app.models.cloud_account import CloudAccount
        from app.connectors.mock import get_connector
        from app.analytics.normalizer import CostNormalizer

        async with AsyncSessionFactory() as db:
            result = await db.execute(
                select(CloudAccount).where(
                    CloudAccount.id == uuid.UUID(account_id),
                    CloudAccount.is_active == True,
                )
            )
            account = result.scalar_one_or_none()
            if not account:
                logger.warning("Account %s not found or inactive", account_id)
                return {"status": "skipped", "reason": "account not found"}

            end_date = date.today()
            start_date = end_date - timedelta(days=days_back)

            connector = get_connector(
                provider=account.provider.value,
                credentials={},  # In prod: decrypt account.credentials_encrypted
            )

            try:
                data_points = await connector.fetch_costs(start_date, end_date)
                normalizer = CostNormalizer(db, account.org_id, account.id)
                count = await normalizer.process(data_points)

                account.last_synced_at = datetime.now(timezone.utc)
                account.sync_error = None

                logger.info("Ingested %d records for account %s", count, account_id)
                return {"status": "success", "records": count}

            except Exception as exc:
                account.sync_error = str(exc)
                logger.error("Ingestion failed for %s: %s", account_id, exc)
                raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1))

    return run_async(_run())


@celery_app.task(name="app.workers.tasks.ingest_all_accounts")
def ingest_all_accounts() -> dict:
    """Trigger ingestion for all active cloud accounts."""
    async def _run():
        from app.database import AsyncSessionFactory
        from app.models.cloud_account import CloudAccount

        async with AsyncSessionFactory() as db:
            result = await db.execute(
                select(CloudAccount).where(CloudAccount.is_active == True)
            )
            accounts = result.scalars().all()

        dispatched = 0
        for account in accounts:
            ingest_account.delay(str(account.id))
            dispatched += 1

        logger.info("Dispatched ingestion for %d accounts", dispatched)
        return {"dispatched": dispatched}

    return run_async(_run())


@celery_app.task(name="app.workers.tasks.run_anomaly_detection_all")
def run_anomaly_detection_all() -> dict:
    """Run anomaly detection for all organizations."""
    async def _run():
        from app.database import AsyncSessionFactory
        from app.models.organization import Organization
        from app.analytics.anomaly import AnomalyDetector

        async with AsyncSessionFactory() as db:
            result = await db.execute(
                select(Organization).where(Organization.is_active == True)
            )
            orgs = result.scalars().all()

        total_anomalies = 0
        for org in orgs:
            from app.database import AsyncSessionFactory
            async with AsyncSessionFactory() as db:
                detector = AnomalyDetector(db, org.id)
                anomalies = await detector.detect_and_save()
                total_anomalies += len(anomalies)

        logger.info("Anomaly detection complete: %d anomalies found", total_anomalies)
        return {"anomalies_found": total_anomalies}

    return run_async(_run())


@celery_app.task(name="app.workers.tasks.refresh_recommendations_all")
def refresh_recommendations_all() -> dict:
    """Refresh cost-saving recommendations for all organizations."""
    async def _run():
        from app.database import AsyncSessionFactory
        from app.models.organization import Organization
        from app.analytics.recommendations import RecommendationEngine

        async with AsyncSessionFactory() as db:
            result = await db.execute(
                select(Organization).where(Organization.is_active == True)
            )
            orgs = result.scalars().all()

        total_recs = 0
        for org in orgs:
            async with AsyncSessionFactory() as db:
                engine = RecommendationEngine(db, org.id)
                recs = await engine.generate_and_save()
                total_recs += len(recs)

        logger.info("Generated %d recommendations total", total_recs)
        return {"recommendations_generated": total_recs}

    return run_async(_run())


@celery_app.task(name="app.workers.tasks.check_budgets_all")
def check_budgets_all() -> dict:
    """Check budget consumption and fire alerts if thresholds are crossed."""
    async def _run():
        from app.database import AsyncSessionFactory
        from app.models.organization import Organization
        from app.analytics.budget_checker import BudgetChecker

        async with AsyncSessionFactory() as db:
            result = await db.execute(
                select(Organization).where(Organization.is_active == True)
            )
            orgs = result.scalars().all()

        total_alerts = 0
        for org in orgs:
            async with AsyncSessionFactory() as db:
                checker = BudgetChecker(db, org.id)
                alerts = await checker.check_and_alert()
                total_alerts += len(alerts)

        return {"alerts_fired": total_alerts}

    return run_async(_run())
