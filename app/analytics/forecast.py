"""
Cost Forecasting Engine using Meta's Prophet.

Why Prophet:
- Handles seasonality automatically (weekly, monthly patterns in cloud spend)
- Robust to missing data and outliers (common in cost data)
- Produces uncertainty intervals (critical for budget planning)
- Well-documented, production-proven at scale

The model is trained on historical daily cost data and predicts
the next N days with 80% confidence intervals.
"""
import logging
import uuid
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.cost_record import CostRecord
from app.models.budget import Budget, BudgetPeriod
from app.schemas.forecast import ForecastPoint, ForecastResponse

logger = logging.getLogger(__name__)
settings = get_settings()

# Minimum days of history needed for a reliable forecast
MIN_HISTORY_DAYS = 30


class ForecastEngine:
    """
    Generates cost forecasts using Prophet.
    Can forecast total spend or drill down by provider/service.
    """

    def __init__(self, db: AsyncSession, org_id: uuid.UUID):
        self.db = db
        self.org_id = org_id

    async def forecast(
        self,
        horizon_days: int = 30,
        provider: str | None = None,
        service: str | None = None,
        budget_id: uuid.UUID | None = None,
    ) -> ForecastResponse:
        """
        Generate a cost forecast for the next `horizon_days` days.
        Returns prediction + confidence interval for each future day.
        """
        # Fetch historical data (at least 90 days for good seasonality detection)
        history_days = max(90, horizon_days * 3)
        end_date = date.today() - timedelta(days=1)  # yesterday (data lag)
        start_date = end_date - timedelta(days=history_days)

        df = await self._fetch_daily_totals(start_date, end_date, provider, service)

        if len(df) < MIN_HISTORY_DAYS:
            logger.warning(
                "Forecast: insufficient data (%d days, need %d)",
                len(df), MIN_HISTORY_DAYS
            )
            return self._empty_forecast(horizon_days, provider, service)

        try:
            from prophet import Prophet  # Import here to avoid startup slowdown
        except ImportError:
            raise RuntimeError("prophet not installed. Run: pip install prophet")

        # Prophet requires columns 'ds' (date) and 'y' (value)
        prophet_df = df.rename(columns={"date": "ds", "amount_usd": "y"})
        prophet_df["ds"] = pd.to_datetime(prophet_df["ds"])

        # Configure Prophet for cloud cost patterns
        model = Prophet(
            changepoint_prior_scale=0.05,    # Conservative — cloud costs don't change direction often
            seasonality_prior_scale=10,       # Strong weekly seasonality (weekends cost less)
            yearly_seasonality=False,         # 90 days history → can't fit yearly
            weekly_seasonality=True,
            daily_seasonality=False,
            interval_width=0.80,             # 80% confidence interval
        )

        model.fit(prophet_df)

        future = model.make_future_dataframe(periods=horizon_days)
        forecast_df = model.predict(future)

        # Only return future predictions (not historical fitted values)
        future_only = forecast_df[forecast_df["ds"].dt.date > end_date].copy()
        future_only["yhat"] = future_only["yhat"].clip(lower=0)
        future_only["yhat_lower"] = future_only["yhat_lower"].clip(lower=0)
        future_only["yhat_upper"] = future_only["yhat_upper"].clip(lower=0)

        points = [
            ForecastPoint(
                date=row["ds"].date(),
                predicted_usd=round(float(row["yhat"]), 2),
                lower_bound_usd=round(float(row["yhat_lower"]), 2),
                upper_bound_usd=round(float(row["yhat_upper"]), 2),
            )
            for _, row in future_only.iterrows()
        ]

        total_predicted = sum(p.predicted_usd for p in points)
        burn_rate = total_predicted / horizon_days if horizon_days > 0 else 0

        # Model quality: R² on training data
        from sklearn.metrics import r2_score
        historical_only = forecast_df[forecast_df["ds"].dt.date <= end_date]
        r2 = float(r2_score(
            prophet_df["y"].values[-len(historical_only):],
            historical_only["yhat"].clip(lower=0).values,
        ))

        # Budget exhaustion check
        days_until_exhausted = await self._budget_exhaustion(
            budget_id, burn_rate, total_predicted
        )

        return ForecastResponse(
            provider=provider,
            service=service,
            horizon_days=horizon_days,
            points=points,
            total_predicted_usd=round(total_predicted, 2),
            burn_rate_daily_usd=round(burn_rate, 2),
            days_until_budget_exhausted=days_until_exhausted,
            confidence=round(max(r2, 0.0), 3),
        )

    async def _fetch_daily_totals(
        self,
        start_date: date,
        end_date: date,
        provider: str | None,
        service: str | None,
    ) -> pd.DataFrame:
        conditions = [
            CostRecord.org_id == self.org_id,
            CostRecord.date >= start_date,
            CostRecord.date <= end_date,
        ]
        if provider:
            conditions.append(CostRecord.provider == provider)
        if service:
            conditions.append(CostRecord.service == service)

        result = await self.db.execute(
            select(CostRecord.date, CostRecord.amount_usd)
            .where(and_(*conditions))
        )
        rows = result.fetchall()
        if not rows:
            return pd.DataFrame(columns=["date", "amount_usd"])

        df = pd.DataFrame(rows, columns=["date", "amount_usd"])
        df["amount_usd"] = df["amount_usd"].astype(float)

        # Aggregate to one row per day
        return (
            df.groupby("date")["amount_usd"]
            .sum()
            .reset_index()
            .sort_values("date")
        )

    async def _budget_exhaustion(
        self,
        budget_id: uuid.UUID | None,
        burn_rate: float,
        total_predicted: float,
    ) -> int | None:
        if not budget_id or burn_rate <= 0:
            return None

        result = await self.db.execute(
            select(Budget).where(Budget.id == budget_id)
        )
        budget = result.scalar_one_or_none()
        if not budget:
            return None

        remaining = budget.amount_usd
        if remaining <= 0:
            return 0

        days = remaining / burn_rate
        return int(days)

    def _empty_forecast(
        self, horizon_days: int, provider: str | None, service: str | None
    ) -> ForecastResponse:
        return ForecastResponse(
            provider=provider,
            service=service,
            horizon_days=horizon_days,
            points=[],
            total_predicted_usd=0.0,
            burn_rate_daily_usd=0.0,
            days_until_budget_exhausted=None,
            confidence=0.0,
        )
