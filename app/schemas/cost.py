"""Schemas for cost data responses — designed for dashboard consumption."""
from datetime import date

from pydantic import BaseModel


class CostByService(BaseModel):
    service: str
    provider: str
    amount_usd: float
    pct_of_total: float


class CostByRegion(BaseModel):
    region: str
    provider: str
    amount_usd: float
    pct_of_total: float


class CostByProvider(BaseModel):
    provider: str
    amount_usd: float
    pct_of_total: float


class CostTrendPoint(BaseModel):
    date: date
    amount_usd: float
    provider: str | None = None
    service: str | None = None


class CostTrend(BaseModel):
    points: list[CostTrendPoint]
    total_usd: float
    avg_daily_usd: float
    period_days: int


class CostSummary(BaseModel):
    """Executive summary — main dashboard card."""
    total_usd: float
    period_start: date
    period_end: date
    vs_previous_period_usd: float
    vs_previous_period_pct: float
    by_provider: list[CostByProvider]
    top_services: list[CostByService]
    top_regions: list[CostByRegion]
    untagged_pct: float          # % of spend with no tags


class CostBreakdown(BaseModel):
    """Detailed breakdown for table views."""
    date: date
    provider: str
    service: str
    region: str
    resource_id: str | None
    amount_usd: float
    tags: dict


class CostAllocation(BaseModel):
    """Cost allocation by team/project (tag-based)."""
    team: str
    amount_usd: float
    pct_of_total: float
    top_services: list[CostByService]
