import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.models.budget import BudgetPeriod


class BudgetCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    amount_usd: float = Field(gt=0)
    period: BudgetPeriod = BudgetPeriod.MONTHLY
    provider: str | None = None
    service: str | None = None
    team_tag: str | None = None
    alert_at_50: bool = True
    alert_at_80: bool = True
    alert_at_100: bool = True
    start_date: date
    end_date: date | None = None


class BudgetUpdate(BaseModel):
    name: str | None = None
    amount_usd: float | None = Field(default=None, gt=0)
    is_active: bool | None = None


class BudgetStatus(BaseModel):
    """Real-time budget consumption status."""
    budget_id: uuid.UUID
    name: str
    amount_usd: float
    period: BudgetPeriod
    spent_usd: float
    remaining_usd: float
    consumed_pct: float
    days_remaining: int
    projected_overage_usd: float | None  # None if within budget


class BudgetResponse(BaseModel):
    id: uuid.UUID
    name: str
    amount_usd: float
    period: BudgetPeriod
    provider: str | None
    service: str | None
    team_tag: str | None
    is_active: bool
    start_date: date
    end_date: date | None
    created_at: datetime

    model_config = {"from_attributes": True}
