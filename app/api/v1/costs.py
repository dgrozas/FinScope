"""
Cost data API endpoints.
All endpoints are org-scoped via the authenticated user.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DB
from app.analytics.cost_engine import CostEngine
from app.schemas.cost import CostAllocation, CostBreakdown, CostSummary, CostTrend

router = APIRouter(prefix="/costs", tags=["costs"])


def _default_dates() -> tuple[date, date]:
    end = date.today()
    start = end - timedelta(days=30)
    return start, end


@router.get("/summary", response_model=CostSummary)
async def get_cost_summary(
    current_user: CurrentUser,
    db: DB,
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    provider: str | None = Query(default=None, description="aws | azure | gcp"),
) -> CostSummary:
    """
    Executive summary for the dashboard header.
    Includes total spend, period comparison, top services, and untagged %.
    """
    if not start_date:
        start_date, end_date = _default_dates()
    if not end_date:
        end_date = date.today()

    engine = CostEngine(db, current_user.org_id)
    return await engine.get_summary(start_date, end_date, provider)


@router.get("/trend", response_model=CostTrend)
async def get_cost_trend(
    current_user: CurrentUser,
    db: DB,
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    provider: str | None = Query(default=None),
    service: str | None = Query(default=None),
) -> CostTrend:
    """
    Daily cost trend for time series charts.
    Can be filtered by provider and/or service.
    """
    if not start_date:
        start_date, end_date = _default_dates()
    if not end_date:
        end_date = date.today()

    engine = CostEngine(db, current_user.org_id)
    return await engine.get_trend(start_date, end_date, provider, service)


@router.get("/breakdown", response_model=list[CostBreakdown])
async def get_cost_breakdown(
    current_user: CurrentUser,
    db: DB,
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    provider: str | None = Query(default=None),
    service: str | None = Query(default=None),
    region: str | None = Query(default=None),
    limit: int = Query(default=200, le=1000),
) -> list[CostBreakdown]:
    """
    Detailed line-item breakdown for the data table view.
    Sorted by cost descending.
    """
    if not start_date:
        start_date, end_date = _default_dates()
    if not end_date:
        end_date = date.today()

    engine = CostEngine(db, current_user.org_id)
    return await engine.get_breakdown(start_date, end_date, provider, service, region, limit)


@router.get("/allocation", response_model=list[CostAllocation])
async def get_cost_allocation(
    current_user: CurrentUser,
    db: DB,
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    tag_key: str = Query(default="team", description="Tag key to group by (team, cost-center, environment...)"),
) -> list[CostAllocation]:
    """
    Cost allocation by tag — e.g., by team or cost center.
    Resources without the tag are grouped as 'Unallocated'.
    Essential for chargeback reporting to CFOs.
    """
    if not start_date:
        start_date, end_date = _default_dates()
    if not end_date:
        end_date = date.today()

    engine = CostEngine(db, current_user.org_id)
    return await engine.get_cost_allocation(start_date, end_date, tag_key)
