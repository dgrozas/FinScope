from datetime import date

from pydantic import BaseModel


class ForecastPoint(BaseModel):
    date: date
    predicted_usd: float
    lower_bound_usd: float    # 80% confidence interval lower
    upper_bound_usd: float    # 80% confidence interval upper


class ForecastResponse(BaseModel):
    provider: str | None        # None = total across all providers
    service: str | None         # None = total across all services
    horizon_days: int
    points: list[ForecastPoint]
    total_predicted_usd: float
    burn_rate_daily_usd: float
    days_until_budget_exhausted: int | None  # None if no budget set or won't exhaust
    confidence: float           # model R² score on training data
