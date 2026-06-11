"""
Cost Forecasting Engine.

Uses linear trend + weekly seasonality with confidence intervals.
Lightweight alternative to Prophet — no external Stan/CmdStan dependency.
"""
import logging
import uuid
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cost_record import CostRecord
from app.models.budget import Budget
from app.schemas.forecast import ForecastPoint, ForecastResponse

logger = logging.getLogger(__name__)

MIN_HISTORY_DAYS = 14


class ForecastEngine:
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
        history_days = max(90, horizon_days * 3)
        end_date = date.today() - timedelta(days=1)
        start_date = end_date - timedelta(days=history_days)

        df = await self._fetch_daily_totals(start_date, end_date, provider, service)

        if len(df) < MIN_HISTORY_DAYS:
            logger.warning("Forecast: insufficient data (%d days)", len(df))
            return self._empty_forecast(horizon_days, provider, service)

        # ── Linear trend fit ────────────────────────────────────────────────────
        y = df["amount_usd"].values.astype(float)
        x = np.arange(len(y))

        # Weighted least squares — recent data matters more
        weights = np.linspace(0.5, 1.0, len(y))
        coeffs = np.polyfit(x, y, deg=1, w=weights)
        trend = np.poly1d(coeffs)

        # Weekly seasonality: average deviation per weekday from the trend
        df["weekday"] = pd.to_datetime(df["date"]).dt.dayofweek
        df["residual"] = y - trend(x)
        seasonal = df.groupby("weekday")["residual"].mean().to_dict()

        # Uncertainty: rolling std of residuals (last 14 days)
        residual_std = float(np.std(df["residual"].values[-14:])) if len(df) >= 14 else float(np.std(df["residual"].values))
        # Widen interval slightly over the horizon
        interval_scale = 1.28  # ~80% confidence

        # ── Generate future points ───────────────────────────────────────────────
        points = []
        for i in range(horizon_days):
            future_date = end_date + timedelta(days=i + 1)
            xi = len(y) + i
            base = float(trend(xi))
            weekday = future_date.weekday()
            seasonality = seasonal.get(weekday, 0.0)
            predicted = max(0.0, base + seasonality)
            # Uncertainty grows with horizon
            horizon_factor = 1.0 + (i / horizon_days) * 0.5
            margin = residual_std * interval_scale * horizon_factor
            points.append(ForecastPoint(
                date=future_date,
                predicted_usd=round(predicted, 2),
                lower_bound_usd=round(max(0.0, predicted - margin), 2),
                upper_bound_usd=round(predicted + margin, 2),
            ))

        total_predicted = sum(p.predicted_usd for p in points)
        burn_rate = total_predicted / horizon_days if horizon_days > 0 else 0.0

        # R² on training data
        y_pred_train = np.array([
            float(trend(xi)) + seasonal.get(
                (pd.Timestamp(df["date"].iloc[xi]) if xi < len(df) else pd.Timestamp(end_date + timedelta(days=xi - len(df) + 1))).dayofweek, 0.0
            )
            for xi in range(len(y))
        ])
        ss_res = float(np.sum((y - y_pred_train) ** 2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = max(0.0, 1.0 - ss_res / ss_tot) if ss_tot > 0 else 0.0

        days_until_exhausted = await self._budget_exhaustion(budget_id, burn_rate, total_predicted)

        return ForecastResponse(
            provider=provider,
            service=service,
            horizon_days=horizon_days,
            points=points,
            total_predicted_usd=round(total_predicted, 2),
            burn_rate_daily_usd=round(burn_rate, 2),
            days_until_budget_exhausted=days_until_exhausted,
            confidence=round(r2, 3),
        )

    async def _fetch_daily_totals(self, start_date, end_date, provider, service):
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
            select(CostRecord.date, CostRecord.amount_usd).where(and_(*conditions))
        )
        rows = result.fetchall()
        if not rows:
            return pd.DataFrame(columns=["date", "amount_usd"])

        df = pd.DataFrame(rows, columns=["date", "amount_usd"])
        df["amount_usd"] = df["amount_usd"].astype(float)
        return df.groupby("date")["amount_usd"].sum().reset_index().sort_values("date")

    async def _budget_exhaustion(self, budget_id, burn_rate, total_predicted):
        if not budget_id or burn_rate <= 0:
            return None
        result = await self.db.execute(select(Budget).where(Budget.id == budget_id))
        budget = result.scalar_one_or_none()
        if not budget or budget.amount_usd <= 0:
            return None
        return int(budget.amount_usd / burn_rate)

    def _empty_forecast(self, horizon_days, provider, service):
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
