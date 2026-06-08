"""
Cost analytics engine using DuckDB for in-process OLAP queries.
DuckDB is embedded (no server needed) and handles analytical queries
over pandas DataFrames much faster than PostgreSQL for aggregation-heavy workloads.

Architecture decision: fetch raw data from PostgreSQL → analyze in DuckDB → return results.
This avoids heavy GROUP BY queries on the transactional DB and gives us SQL flexibility
for complex aggregations without adding a separate analytics database.
"""
import logging
import uuid
from datetime import date

import duckdb
import pandas as pd
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cost_record import CostRecord
from app.schemas.cost import (
    CostAllocation,
    CostBreakdown,
    CostByProvider,
    CostByRegion,
    CostByService,
    CostSummary,
    CostTrend,
    CostTrendPoint,
)

logger = logging.getLogger(__name__)


class CostEngine:
    """
    Main analytics engine.
    All public methods take org_id + date range and return typed schemas.
    """

    def __init__(self, db: AsyncSession, org_id: uuid.UUID):
        self.db = db
        self.org_id = org_id

    async def get_summary(
        self,
        start_date: date,
        end_date: date,
        provider: str | None = None,
    ) -> CostSummary:
        """
        Executive cost summary for the dashboard header card.
        Includes period-over-period comparison.
        """
        df = await self._fetch_dataframe(start_date, end_date, provider)
        if df.empty:
            return self._empty_summary(start_date, end_date)

        period_days = (end_date - start_date).days
        prev_start = date.fromordinal(start_date.toordinal() - period_days)
        prev_end = start_date

        prev_df = await self._fetch_dataframe(prev_start, prev_end, provider)

        total = float(df["amount_usd"].sum())
        prev_total = float(prev_df["amount_usd"].sum()) if not prev_df.empty else 0.0
        delta = total - prev_total
        delta_pct = (delta / prev_total * 100) if prev_total > 0 else 0.0

        # By provider
        by_provider = [
            CostByProvider(
                provider=row["provider"],
                amount_usd=float(row["amount_usd"]),
                pct_of_total=float(row["amount_usd"] / total * 100) if total > 0 else 0,
            )
            for _, row in df.groupby("provider")["amount_usd"].sum().reset_index().iterrows()
        ]

        # Top 10 services
        top_services_df = (
            df.groupby(["service", "provider"])["amount_usd"]
            .sum()
            .reset_index()
            .sort_values("amount_usd", ascending=False)
            .head(10)
        )
        top_services = [
            CostByService(
                service=row["service"],
                provider=row["provider"],
                amount_usd=float(row["amount_usd"]),
                pct_of_total=float(row["amount_usd"] / total * 100) if total > 0 else 0,
            )
            for _, row in top_services_df.iterrows()
        ]

        # Top regions
        top_regions_df = (
            df.groupby(["region", "provider"])["amount_usd"]
            .sum()
            .reset_index()
            .sort_values("amount_usd", ascending=False)
            .head(5)
        )
        top_regions = [
            CostByRegion(
                region=row["region"],
                provider=row["provider"],
                amount_usd=float(row["amount_usd"]),
                pct_of_total=float(row["amount_usd"] / total * 100) if total > 0 else 0,
            )
            for _, row in top_regions_df.iterrows()
        ]

        # Untagged percentage
        untagged_mask = df["tags"].apply(lambda t: not bool(t))
        untagged_cost = float(df[untagged_mask]["amount_usd"].sum())
        untagged_pct = (untagged_cost / total * 100) if total > 0 else 0.0

        return CostSummary(
            total_usd=round(total, 2),
            period_start=start_date,
            period_end=end_date,
            vs_previous_period_usd=round(delta, 2),
            vs_previous_period_pct=round(delta_pct, 1),
            by_provider=by_provider,
            top_services=top_services,
            top_regions=top_regions,
            untagged_pct=round(untagged_pct, 1),
        )

    async def get_trend(
        self,
        start_date: date,
        end_date: date,
        provider: str | None = None,
        service: str | None = None,
        group_by: str = "day",  # day | provider | service
    ) -> CostTrend:
        """Daily cost trend for time series charts."""
        df = await self._fetch_dataframe(start_date, end_date, provider, service)
        if df.empty:
            return CostTrend(points=[], total_usd=0, avg_daily_usd=0, period_days=0)

        daily = df.groupby(["date", "provider"])["amount_usd"].sum().reset_index()

        points = [
            CostTrendPoint(
                date=row["date"],
                amount_usd=round(float(row["amount_usd"]), 2),
                provider=row["provider"],
            )
            for _, row in daily.iterrows()
        ]
        total = float(df["amount_usd"].sum())
        period_days = (end_date - start_date).days or 1

        return CostTrend(
            points=points,
            total_usd=round(total, 2),
            avg_daily_usd=round(total / period_days, 2),
            period_days=period_days,
        )

    async def get_breakdown(
        self,
        start_date: date,
        end_date: date,
        provider: str | None = None,
        service: str | None = None,
        region: str | None = None,
        limit: int = 500,
    ) -> list[CostBreakdown]:
        """Detailed line-item breakdown for the data table."""
        df = await self._fetch_dataframe(start_date, end_date, provider, service, region)
        if df.empty:
            return []

        return [
            CostBreakdown(
                date=row["date"],
                provider=row["provider"],
                service=row["service"],
                region=row["region"],
                resource_id=row.get("resource_id"),
                amount_usd=round(float(row["amount_usd"]), 4),
                tags=row["tags"] if isinstance(row["tags"], dict) else {},
            )
            for _, row in df.sort_values("amount_usd", ascending=False).head(limit).iterrows()
        ]

    async def get_cost_allocation(
        self,
        start_date: date,
        end_date: date,
        tag_key: str = "team",
    ) -> list[CostAllocation]:
        """
        Cost allocation by tag value (e.g., by team).
        Resources without the tag are grouped as 'Unallocated'.
        """
        df = await self._fetch_dataframe(start_date, end_date)
        if df.empty:
            return []

        # Extract tag value for each row
        df["tag_value"] = df["tags"].apply(
            lambda tags: tags.get(tag_key, "Unallocated") if isinstance(tags, dict) else "Unallocated"
        )

        total = float(df["amount_usd"].sum())
        allocations = []

        for tag_value, group in df.groupby("tag_value"):
            team_total = float(group["amount_usd"].sum())

            # Top services for this team
            top_svcs = (
                group.groupby(["service", "provider"])["amount_usd"]
                .sum()
                .reset_index()
                .sort_values("amount_usd", ascending=False)
                .head(3)
            )
            top_services = [
                CostByService(
                    service=row["service"],
                    provider=row["provider"],
                    amount_usd=float(row["amount_usd"]),
                    pct_of_total=float(row["amount_usd"] / team_total * 100),
                )
                for _, row in top_svcs.iterrows()
            ]

            allocations.append(CostAllocation(
                team=str(tag_value),
                amount_usd=round(team_total, 2),
                pct_of_total=round(team_total / total * 100, 1) if total > 0 else 0,
                top_services=top_services,
            ))

        return sorted(allocations, key=lambda x: x.amount_usd, reverse=True)

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _fetch_dataframe(
        self,
        start_date: date,
        end_date: date,
        provider: str | None = None,
        service: str | None = None,
        region: str | None = None,
    ) -> pd.DataFrame:
        """Fetch cost records from PostgreSQL into a pandas DataFrame."""
        conditions = [
            CostRecord.org_id == self.org_id,
            CostRecord.date >= start_date,
            CostRecord.date <= end_date,
        ]
        if provider:
            conditions.append(CostRecord.provider == provider)
        if service:
            conditions.append(CostRecord.service == service)
        if region:
            conditions.append(CostRecord.region == region)

        result = await self.db.execute(
            select(
                CostRecord.date,
                CostRecord.provider,
                CostRecord.service,
                CostRecord.region,
                CostRecord.resource_id,
                CostRecord.amount_usd,
                CostRecord.tags,
            ).where(and_(*conditions))
        )
        rows = result.fetchall()

        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows, columns=[
            "date", "provider", "service", "region",
            "resource_id", "amount_usd", "tags"
        ])
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df["amount_usd"] = df["amount_usd"].astype(float)
        return df

    def _empty_summary(self, start_date: date, end_date: date) -> CostSummary:
        return CostSummary(
            total_usd=0.0,
            period_start=start_date,
            period_end=end_date,
            vs_previous_period_usd=0.0,
            vs_previous_period_pct=0.0,
            by_provider=[],
            top_services=[],
            top_regions=[],
            untagged_pct=0.0,
        )
