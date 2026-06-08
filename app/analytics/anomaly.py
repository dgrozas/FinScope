"""
Anomaly Detection Engine.
Algorithm: Rolling Z-Score + IQR hybrid approach.

Why this combination:
- Z-score alone fails with skewed distributions (cloud costs are right-skewed)
- IQR alone misses gradual trend shifts
- Combined: z-score catches spikes against the rolling baseline,
  IQR validates they're true outliers (not just trend acceleration)

Sensitivity tunable via ANOMALY_ZSCORE_THRESHOLD in config.
"""
import logging
import uuid
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import select, and_, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.alert import Alert, AlertSeverity, AlertType
from app.models.cost_record import CostRecord

logger = logging.getLogger(__name__)
settings = get_settings()


class AnomalyDetector:
    """
    Detects unusual cost spikes at the (provider, service, region) granularity.
    Saves detected anomalies as Alert records for the dashboard.
    """

    def __init__(self, db: AsyncSession, org_id: uuid.UUID):
        self.db = db
        self.org_id = org_id
        self.window = settings.anomaly_rolling_window
        self.threshold = settings.anomaly_zscore_threshold

    async def detect_and_save(self, target_date: date | None = None) -> list[Alert]:
        """
        Run anomaly detection for target_date (default: yesterday).
        Returns list of Alert objects created.
        """
        if target_date is None:
            target_date = date.today() - timedelta(days=1)

        # Fetch enough history for the rolling window + the target date
        history_start = target_date - timedelta(days=self.window * 2)

        result = await self.db.execute(
            select(
                CostRecord.date,
                CostRecord.provider,
                CostRecord.service,
                CostRecord.region,
                CostRecord.amount_usd,
            ).where(
                and_(
                    CostRecord.org_id == self.org_id,
                    CostRecord.date >= history_start,
                    CostRecord.date <= target_date,
                )
            )
        )
        rows = result.fetchall()
        if not rows:
            logger.info("AnomalyDetector: no data for org %s", self.org_id)
            return []

        df = pd.DataFrame(rows, columns=["date", "provider", "service", "region", "amount_usd"])
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df["amount_usd"] = df["amount_usd"].astype(float)

        # Aggregate to daily total per (provider, service, region)
        daily = (
            df.groupby(["date", "provider", "service", "region"])["amount_usd"]
            .sum()
            .reset_index()
        )

        alerts = []
        groups = daily.groupby(["provider", "service", "region"])

        for (provider, service, region), group in groups:
            group = group.sort_values("date")
            if len(group) < self.window + 1:
                continue  # Not enough history

            # Rolling stats on all days BEFORE target_date
            history = group[group["date"] < target_date]["amount_usd"].values
            if len(history) < 7:
                continue

            target_row = group[group["date"] == target_date]
            if target_row.empty:
                continue

            target_cost = float(target_row["amount_usd"].iloc[0])
            baseline = float(np.mean(history[-self.window:]))
            std = float(np.std(history[-self.window:]))

            if std == 0:
                continue  # Constant cost — no anomaly possible

            z_score = (target_cost - baseline) / std

            # IQR check
            q75, q25 = np.percentile(history[-self.window:], [75, 25])
            iqr = q75 - q25
            iqr_upper = q75 + 1.5 * iqr

            is_spike = z_score > self.threshold and target_cost > iqr_upper
            if not is_spike:
                continue

            deviation_pct = ((target_cost - baseline) / baseline * 100) if baseline > 0 else 0

            severity = (
                AlertSeverity.CRITICAL if z_score > self.threshold * 1.5
                else AlertSeverity.WARNING
            )

            alert = Alert(
                org_id=self.org_id,
                alert_type=AlertType.ANOMALY,
                severity=severity,
                title=f"Unusual {provider.upper()} {service} spend detected",
                description=(
                    f"{service} in {region} spent ${target_cost:,.2f} on {target_date}, "
                    f"{deviation_pct:.0f}% above the {self.window}-day baseline "
                    f"(${baseline:,.2f}/day). Z-score: {z_score:.2f}."
                ),
                provider=provider,
                service=service,
                amount_usd=target_cost,
                expected_usd=round(baseline, 2),
                deviation_pct=round(deviation_pct, 1),
            )
            self.db.add(alert)
            alerts.append(alert)
            logger.warning(
                "Anomaly: %s %s %s — $%.2f vs baseline $%.2f (z=%.2f)",
                provider, service, region, target_cost, baseline, z_score
            )

        if alerts:
            await self.db.flush()
            logger.info("Anomaly detection: %d anomalies saved for org %s", len(alerts), self.org_id)

        return alerts

    async def get_service_baseline(
        self,
        provider: str,
        service: str,
        region: str,
        as_of: date,
    ) -> dict:
        """Return baseline stats for a specific service — used in alert descriptions."""
        history_start = as_of - timedelta(days=self.window * 2)
        result = await self.db.execute(
            select(CostRecord.date, CostRecord.amount_usd).where(
                and_(
                    CostRecord.org_id == self.org_id,
                    CostRecord.provider == provider,
                    CostRecord.service == service,
                    CostRecord.region == region,
                    CostRecord.date >= history_start,
                    CostRecord.date < as_of,
                )
            )
        )
        rows = result.fetchall()
        if not rows:
            return {"mean": 0, "std": 0, "samples": 0}

        amounts = [float(r[1]) for r in rows]
        return {
            "mean": round(float(np.mean(amounts[-self.window:])), 2),
            "std": round(float(np.std(amounts[-self.window:])), 2),
            "samples": len(amounts),
        }
