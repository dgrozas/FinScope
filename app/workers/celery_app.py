"""
Celery application configuration.
Workers handle background ingestion jobs so the API stays responsive.
Beat scheduler triggers nightly syncs at 02:00 UTC.
"""
from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "finscope",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,           # Only ack after task completes (safe retry on crash)
    worker_prefetch_multiplier=1,  # Fair queue — don't starve long tasks
    task_soft_time_limit=600,      # 10 min soft limit
    task_time_limit=900,           # 15 min hard limit
    result_expires=3600,           # Results kept 1h in Redis
)

# ── Scheduled tasks (Celery Beat) ─────────────────────────────────────────────
celery_app.conf.beat_schedule = {
    # Nightly ingestion for all active cloud accounts
    "nightly-cost-ingestion": {
        "task": "app.workers.tasks.ingest_all_accounts",
        "schedule": crontab(hour=2, minute=0),  # 02:00 UTC daily
        "args": (),
    },
    # Anomaly detection run after ingestion
    "nightly-anomaly-detection": {
        "task": "app.workers.tasks.run_anomaly_detection_all",
        "schedule": crontab(hour=3, minute=0),  # 03:00 UTC daily
        "args": (),
    },
    # Refresh recommendations weekly (Sunday 04:00 UTC)
    "weekly-recommendations": {
        "task": "app.workers.tasks.refresh_recommendations_all",
        "schedule": crontab(hour=4, minute=0, day_of_week=0),
        "args": (),
    },
    # Budget status check — 3x daily
    "budget-check": {
        "task": "app.workers.tasks.check_budgets_all",
        "schedule": crontab(hour="8,14,20", minute=0),
        "args": (),
    },
}
