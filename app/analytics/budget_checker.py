"""
Budget Checker — monitors spending against defined budgets and fires alerts.
Runs 3x daily via Celery Beat. Prevents duplicate alerts via DB check.
"""
import logging
import uuid
from datetime import date, timedelta

from sqlalchemy import and_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alert import Alert, AlertSeverity, AlertType
from app.models.budget import Budget, BudgetPeriod
from app.models.cost_record import CostRecord
from app.schemas.budget import BudgetStatus

logger = logging.getLogger(__name__)


class BudgetChecker:

    def __init__(self, db: AsyncSession, org_id: uuid.UUID):
        self.db = db
        self.org_id = org_id

    async def check_and_alert(self) -> list[Alert]:
        """Check all active budgets and fire threshold alerts. Returns new alerts created."""
        result = await self.db.execute(
            select(Budget).where(
                Budget.org_id == self.org_id,
                Budget.is_active == True,
            )
        )
        budgets = result.scalars().all()
        alerts = []

        for budget in budgets:
            status = await self.get_budget_status(budget)
            new_alerts = await self._evaluate_thresholds(budget, status)
            alerts.extend(new_alerts)

        return alerts

    async def get_budget_status(self, budget: Budget) -> BudgetStatus:
        """Calculate real-time consumption status for a budget."""
        start, end = self._period_dates(budget)
        today = date.today()
        days_remaining = max((end - today).days, 0)

        conditions = [
            CostRecord.org_id == self.org_id,
            CostRecord.date >= start,
            CostRecord.date <= min(today, end),
        ]
        if budget.provider:
            conditions.append(CostRecord.provider == budget.provider)
        if budget.service:
            conditions.append(CostRecord.service == budget.service)

        result = await self.db.execute(
            select(func.sum(CostRecord.amount_usd)).where(and_(*conditions))
        )
        spent = float(result.scalar() or 0)
        remaining = max(budget.amount_usd - spent, 0)
        consumed_pct = (spent / budget.amount_usd * 100) if budget.amount_usd > 0 else 0

        # Project overage based on current burn rate
        elapsed_days = (today - start).days + 1
        burn_rate = spent / elapsed_days if elapsed_days > 0 else 0
        projected_total = burn_rate * (end - start).days
        projected_overage = max(projected_total - budget.amount_usd, 0) if projected_total > 0 else None

        return BudgetStatus(
            budget_id=budget.id,
            name=budget.name,
            amount_usd=budget.amount_usd,
            period=budget.period,
            spent_usd=round(spent, 2),
            remaining_usd=round(remaining, 2),
            consumed_pct=round(consumed_pct, 1),
            days_remaining=days_remaining,
            projected_overage_usd=round(projected_overage, 2) if projected_overage else None,
        )

    async def _evaluate_thresholds(self, budget: Budget, status: BudgetStatus) -> list[Alert]:
        """Fire alerts for crossed thresholds. Deduplicates against recent alerts."""
        new_alerts = []
        thresholds = []

        if budget.alert_at_50 and status.consumed_pct >= 50:
            thresholds.append((50, AlertType.BUDGET_50, AlertSeverity.INFO))
        if budget.alert_at_80 and status.consumed_pct >= 80:
            thresholds.append((80, AlertType.BUDGET_80, AlertSeverity.WARNING))
        if budget.alert_at_100 and status.consumed_pct >= 100:
            thresholds.append((100, AlertType.BUDGET_100, AlertSeverity.CRITICAL))

        for threshold_pct, alert_type, severity in thresholds:
            if not await self._already_alerted_today(alert_type, budget.id):
                alert = Alert(
                    org_id=self.org_id,
                    alert_type=alert_type,
                    severity=severity,
                    title=f"Budget alert: {budget.name} at {threshold_pct}%",
                    description=(
                        f"Budget '{budget.name}' has consumed {status.consumed_pct:.1f}% "
                        f"(${status.spent_usd:,.2f} of ${budget.amount_usd:,.2f}). "
                        f"{status.days_remaining} days remaining in the period."
                    ),
                    provider=budget.provider,
                    service=budget.service,
                    amount_usd=status.spent_usd,
                    expected_usd=budget.amount_usd,
                    deviation_pct=status.consumed_pct,
                )
                self.db.add(alert)
                new_alerts.append(alert)

        if new_alerts:
            await self.db.flush()

        return new_alerts

    async def _already_alerted_today(self, alert_type: AlertType, budget_id: uuid.UUID) -> bool:
        """Prevent duplicate alerts for the same budget on the same day."""
        today_start = date.today()
        result = await self.db.execute(
            select(Alert).where(
                and_(
                    Alert.org_id == self.org_id,
                    Alert.alert_type == alert_type,
                    Alert.triggered_at >= today_start,
                )
            ).limit(1)
        )
        return result.scalar_one_or_none() is not None

    def _period_dates(self, budget: Budget) -> tuple[date, date]:
        today = date.today()
        if budget.period == BudgetPeriod.MONTHLY:
            start = today.replace(day=1)
            # Last day of current month
            next_month = today.replace(day=28) + timedelta(days=4)
            end = next_month - timedelta(days=next_month.day)
        elif budget.period == BudgetPeriod.QUARTERLY:
            quarter = (today.month - 1) // 3
            start = today.replace(month=quarter * 3 + 1, day=1)
            end_month = quarter * 3 + 3
            end = today.replace(month=end_month, day=1) + timedelta(days=31)
            end = end.replace(day=1) - timedelta(days=1)
        else:  # ANNUAL
            start = today.replace(month=1, day=1)
            end = today.replace(month=12, day=31)

        return budget.start_date or start, budget.end_date or end


from datetime import timedelta  # noqa: E402 (needed for _period_dates)
