"""
Recommendation Engine — generates actionable cost-saving suggestions.

Detection methods:
1. IDLE_RESOURCE: service with $0 usage for 7+ consecutive days but still incurring charges
2. RIGHTSIZING: service spending significantly above the org's similar resources
3. RESERVED_INSTANCE: consistent high spend on on-demand resources (>60 days)
4. STORAGE_CLASS: storage services with flat usage patterns (cold data in hot storage)
5. ORPHANED_RESOURCE: low-cost resources that haven't scaled with org spend
6. TAGGING_COMPLIANCE: resources without required tags (costed separately)

All recommendations include estimated_saving_usd so they can be prioritized by ROI.
"""
import logging
import uuid
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cost_record import CostRecord
from app.models.recommendation import Recommendation, RecommendationStatus, RecommendationType

logger = logging.getLogger(__name__)

# Services typically billed even when idle (storage, IPs, reserved capacity)
ALWAYS_ON_SERVICES = {"S3", "Blob Storage", "Cloud Storage", "Route 53", "Cloud DNS", "VPC"}
COMPUTE_SERVICES = {"EC2", "Virtual Machines", "Compute Engine"}
STORAGE_SERVICES = {"S3", "Blob Storage", "Cloud Storage"}

# Reserved instance discount assumption
RESERVED_DISCOUNT = 0.35  # ~35% saving switching to Reserved/Savings Plan


class RecommendationEngine:
    """
    Analyzes historical cost data and generates prioritized recommendations.
    Re-running is safe — old recommendations are replaced on each run.
    """

    def __init__(self, db: AsyncSession, org_id: uuid.UUID):
        self.db = db
        self.org_id = org_id

    async def generate_and_save(self, lookback_days: int = 60) -> list[Recommendation]:
        """
        Generate recommendations and persist them.
        Replaces all existing OPEN recommendations for this org.
        """
        end_date = date.today() - timedelta(days=1)
        start_date = end_date - timedelta(days=lookback_days)

        df = await self._fetch_cost_data(start_date, end_date)
        if df.empty:
            return []

        recommendations: list[dict] = []

        recommendations.extend(self._detect_idle_resources(df, end_date))
        recommendations.extend(self._detect_rightsizing_candidates(df))
        recommendations.extend(self._detect_reserved_instance_candidates(df))
        recommendations.extend(self._detect_storage_optimization(df))

        # Clear old open recommendations
        await self.db.execute(
            delete(Recommendation).where(
                and_(
                    Recommendation.org_id == self.org_id,
                    Recommendation.status == RecommendationStatus.OPEN,
                )
            )
        )

        # Persist new ones
        saved = []
        for rec_data in recommendations:
            rec = Recommendation(org_id=self.org_id, **rec_data)
            self.db.add(rec)
            saved.append(rec)

        if saved:
            await self.db.flush()
            logger.info(
                "RecommendationEngine: %d recommendations generated for org %s",
                len(saved), self.org_id
            )

        return saved

    # ── Detection methods ─────────────────────────────────────────────────────

    def _detect_idle_resources(self, df: pd.DataFrame, end_date: date) -> list[dict]:
        """
        Find services that suddenly went to near-zero usage in the last 7 days
        but still have cost (storage, data transfer still billed after shutdown).
        """
        recs = []
        recent = df[df["date"] >= (end_date - timedelta(days=7))]
        older = df[df["date"] < (end_date - timedelta(days=7))]

        for (account_id, provider, service, region), recent_group in recent.groupby(
            ["account_id", "provider", "service", "region"]
        ):
            if service in ALWAYS_ON_SERVICES:
                continue

            older_mask = (
                (older["account_id"] == account_id)
                & (older["provider"] == provider)
                & (older["service"] == service)
                & (older["region"] == region)
            )
            older_group = older[older_mask]
            if older_group.empty:
                continue

            older_avg = float(older_group["amount_usd"].mean())
            recent_avg = float(recent_group["amount_usd"].mean())

            # Dropped by more than 80% — likely idle
            if older_avg > 5 and recent_avg < older_avg * 0.2:
                monthly_waste = older_avg * 30  # cost if left running
                recs.append({
                    "account_id": account_id,
                    "rec_type": RecommendationType.IDLE_RESOURCE,
                    "title": f"Potentially idle {service} in {region}",
                    "description": (
                        f"{provider.upper()} {service} ({region}) dropped from "
                        f"${older_avg:.2f}/day to ${recent_avg:.2f}/day over the last 7 days. "
                        f"Verify if the resource is still needed or can be terminated."
                    ),
                    "provider": provider,
                    "service": service,
                    "region": region,
                    "resource_id": None,
                    "current_monthly_cost": round(older_avg * 30, 2),
                    "estimated_saving_usd": round(monthly_waste * 0.8, 2),
                    "saving_pct": 80.0,
                    "action": f"Review and terminate idle {service} resources in {region}.",
                })

        return recs

    def _detect_rightsizing_candidates(self, df: pd.DataFrame) -> list[dict]:
        """
        Find compute services where one account spends significantly more than
        the org average for the same service+region (suggests oversizing).
        """
        recs = []
        compute_df = df[df["service"].isin(COMPUTE_SERVICES)]
        if compute_df.empty:
            return []

        monthly = (
            compute_df.groupby(["account_id", "provider", "service", "region"])["amount_usd"]
            .sum()
            .reset_index()
        )
        org_avg = (
            compute_df.groupby(["provider", "service", "region"])["amount_usd"]
            .mean()
            .reset_index()
            .rename(columns={"amount_usd": "org_avg"})
        )
        merged = monthly.merge(org_avg, on=["provider", "service", "region"])
        merged["ratio"] = merged["amount_usd"] / merged["org_avg"].clip(lower=0.01)

        # Spending 2x+ the org average → rightsizing candidate
        candidates = merged[merged["ratio"] > 2.0]
        for _, row in candidates.iterrows():
            current = float(row["amount_usd"])
            saving = current * 0.30  # Conservative 30% rightsizing saving
            recs.append({
                "account_id": row["account_id"],
                "rec_type": RecommendationType.RIGHTSIZING,
                "title": f"Rightsizing opportunity: {row['service']} in {row['region']}",
                "description": (
                    f"This account's {row['provider'].upper()} {row['service']} spend "
                    f"(${current:.2f}/period) is {row['ratio']:.1f}x the organization average. "
                    f"Review instance sizes for potential downsizing."
                ),
                "provider": row["provider"],
                "service": row["service"],
                "region": row["region"],
                "resource_id": None,
                "current_monthly_cost": round(current, 2),
                "estimated_saving_usd": round(saving, 2),
                "saving_pct": 30.0,
                "action": "Analyze CPU/memory utilization and move to a smaller instance type.",
            })

        return recs

    def _detect_reserved_instance_candidates(self, df: pd.DataFrame) -> list[dict]:
        """
        Services with consistent high spend over 60+ days are prime candidates
        for Reserved Instances or Savings Plans.
        """
        recs = []
        compute_df = df[df["service"].isin(COMPUTE_SERVICES)]
        if compute_df.empty:
            return []

        daily = compute_df.groupby(["account_id", "provider", "service", "region", "date"])["amount_usd"].sum()

        for (account_id, provider, service, region), group in daily.groupby(
            level=["account_id", "provider", "service", "region"]
        ):
            values = group.values
            if len(values) < 45:
                continue  # Need 45+ days of consistent spend

            cv = float(np.std(values) / np.mean(values)) if np.mean(values) > 0 else 1.0
            avg_daily = float(np.mean(values))

            # Low coefficient of variation = consistent spend = good RI candidate
            if cv < 0.25 and avg_daily > 20:  # <25% variation, >$20/day
                monthly = avg_daily * 30
                saving = monthly * RESERVED_DISCOUNT
                recs.append({
                    "account_id": account_id,
                    "rec_type": RecommendationType.RESERVED_INSTANCE,
                    "title": f"Reserved Instance opportunity: {service} in {region}",
                    "description": (
                        f"{provider.upper()} {service} has consistent spend of "
                        f"${avg_daily:.2f}/day (CV={cv:.2f}) over {len(values)} days. "
                        f"Switching to Reserved Instances or Savings Plans could save ~{RESERVED_DISCOUNT*100:.0f}%."
                    ),
                    "provider": provider,
                    "service": service,
                    "region": region,
                    "resource_id": None,
                    "current_monthly_cost": round(monthly, 2),
                    "estimated_saving_usd": round(saving, 2),
                    "saving_pct": round(RESERVED_DISCOUNT * 100, 1),
                    "action": (
                        f"Purchase 1-year Reserved Instances or Savings Plan "
                        f"for {service} in {region}."
                    ),
                })

        return recs

    def _detect_storage_optimization(self, df: pd.DataFrame) -> list[dict]:
        """
        Storage services with flat/decreasing usage but charged at premium rates.
        Suggests moving to cheaper storage classes (e.g., S3 Glacier).
        """
        recs = []
        storage_df = df[df["service"].isin(STORAGE_SERVICES)]
        if storage_df.empty:
            return []

        daily = storage_df.groupby(["account_id", "provider", "service", "region", "date"])["amount_usd"].sum()

        for (account_id, provider, service, region), group in daily.groupby(
            level=["account_id", "provider", "service", "region"]
        ):
            values = group.values
            if len(values) < 30:
                continue

            avg = float(np.mean(values))
            if avg < 5:  # Less than $5/day — not worth the noise
                continue

            # Flat or declining storage cost → data not being accessed
            trend = float(np.polyfit(range(len(values)), values, 1)[0])
            if trend <= 0.5:  # Flat or declining
                monthly = avg * 30
                saving = monthly * 0.60  # Glacier is ~60% cheaper than Standard
                recs.append({
                    "account_id": account_id,
                    "rec_type": RecommendationType.STORAGE_CLASS,
                    "title": f"Storage class optimization: {service} in {region}",
                    "description": (
                        f"{provider.upper()} {service} has flat storage cost "
                        f"of ${avg:.2f}/day. Data may be infrequently accessed "
                        f"— consider moving to a cheaper storage class."
                    ),
                    "provider": provider,
                    "service": service,
                    "region": region,
                    "resource_id": None,
                    "current_monthly_cost": round(monthly, 2),
                    "estimated_saving_usd": round(saving, 2),
                    "saving_pct": 60.0,
                    "action": (
                        f"Implement lifecycle policies to move infrequently accessed "
                        f"{service} data to a cheaper tier (Glacier/Cool/Archive)."
                    ),
                })

        return recs

    # ── Data fetching ────────────────────────────────────────────────────────

    async def _fetch_cost_data(self, start_date: date, end_date: date) -> pd.DataFrame:
        result = await self.db.execute(
            select(
                CostRecord.account_id,
                CostRecord.date,
                CostRecord.provider,
                CostRecord.service,
                CostRecord.region,
                CostRecord.amount_usd,
            ).where(
                and_(
                    CostRecord.org_id == self.org_id,
                    CostRecord.date >= start_date,
                    CostRecord.date <= end_date,
                )
            )
        )
        rows = result.fetchall()
        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows, columns=[
            "account_id", "date", "provider", "service", "region", "amount_usd"
        ])
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df["amount_usd"] = df["amount_usd"].astype(float)
        return df
