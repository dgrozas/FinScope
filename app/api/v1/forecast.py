"""Forecast API endpoints."""
import uuid
from fastapi import APIRouter, Query
from app.api.deps import CurrentUser, DB
from app.analytics.forecast import ForecastEngine
from app.schemas.forecast import ForecastResponse

router = APIRouter(prefix="/forecast", tags=["forecast"])


@router.get("", response_model=ForecastResponse)
async def get_forecast(
    current_user: CurrentUser,
    db: DB,
    horizon_days: int = Query(default=30, ge=7, le=90, description="Days to forecast (7-90)"),
    provider: str | None = Query(default=None, description="aws | azure | gcp"),
    service: str | None = Query(default=None, description="Filter by specific service"),
    budget_id: uuid.UUID | None = Query(default=None, description="Budget ID to check exhaustion against"),
) -> ForecastResponse:
    """
    Forecast cloud spend for the next N days using Prophet.
    Returns daily predictions with 80% confidence intervals.
    Optionally checks against a budget to estimate days until exhausted.
    """
    engine = ForecastEngine(db, current_user.org_id)
    return await engine.forecast(
        horizon_days=horizon_days,
        provider=provider,
        service=service,
        budget_id=budget_id,
    )
