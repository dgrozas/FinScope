"""
Tagging Compliance Engine.
Evaluates resource tagging against a required tag policy and scores compliance.
Without proper tagging, cost allocation is impossible — this module enforces hygiene.
"""
import logging
import uuid
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cost_record import CostRecord

logger = logging.getLogger(__name__)

# Default required tags — in production these would be configurable per org
DEFAULT_REQUIRED_TAGS = ["team", "environment", "cost-center"]


class TaggingComplianceEngine:
    """
    Analyzes tag coverage across all cloud resources.
    Returns compliance score and list of non-compliant resources.
    """

    def __init__(self, db: AsyncSession, org_id: uuid.UUID):
        self.db = db
        self.org_id = org_id

    async def get_compliance_report(
        self,
        required_tags: list[str] | None = None,
        lookback_days: int = 30,
    ) -> dict:
        """
        Generate a tagging compliance report.
        Returns overall score, per-tag scores, and non-compliant resource details.
        """
        required = required_tags or DEFAULT_REQUIRED_TAGS
        end_date = date.today() - timedelta(days=1)
        start_date = end_date - timedelta(days=lookback_days)

        df = await self._fetch_resources_with_tags(start_date, end_date)
        if df.empty:
            return self._empty_report(required)

        total_resources = len(df)
        total_cost = float(df["amount_usd"].sum())

        tag_scores = {}
        for tag in required:
            df[f"has_{tag}"] = df["tags"].apply(
                lambda t: tag in t and bool(t[tag]) if isinstance(t, dict) else False
            )
            tagged_count = int(df[f"has_{tag}"].sum())
            tag_scores[tag] = {
                "compliant_count": tagged_count,
                "total_count": total_resources,
                "compliance_pct": round(tagged_count / total_resources * 100, 1),
            }

        # Overall: fully compliant = has ALL required tags
        fully_compliant = df.apply(
            lambda row: all(
                isinstance(row["tags"], dict) and tag in row["tags"] and bool(row["tags"][tag])
                for tag in required
            ),
            axis=1,
        )
        compliant_count = int(fully_compliant.sum())
        overall_pct = round(compliant_count / total_resources * 100, 1)

        # Non-compliant resources with their cost (biggest offenders first)
        non_compliant_df = df[~fully_compliant].copy()
        non_compliant_df["missing_tags"] = non_compliant_df["tags"].apply(
            lambda t: [tag for tag in required if not (isinstance(t, dict) and t.get(tag))]
        )

        top_non_compliant = (
            non_compliant_df.groupby(["provider", "service", "region"])
            .agg(
                total_cost=("amount_usd", "sum"),
                missing_tags=("missing_tags", "first"),
            )
            .reset_index()
            .sort_values("total_cost", ascending=False)
            .head(20)
        )

        return {
            "summary": {
                "overall_compliance_pct": overall_pct,
                "compliant_resources": compliant_count,
                "total_resources": total_resources,
                "untagged_cost_usd": round(
                    float(df[~fully_compliant]["amount_usd"].sum()), 2
                ),
                "total_cost_usd": round(total_cost, 2),
            },
            "by_tag": tag_scores,
            "top_non_compliant": [
                {
                    "provider": row["provider"],
                    "service": row["service"],
                    "region": row["region"],
                    "monthly_cost_usd": round(float(row["total_cost"]), 2),
                    "missing_tags": row["missing_tags"],
                }
                for _, row in top_non_compliant.iterrows()
            ],
            "required_tags": required,
        }

    async def _fetch_resources_with_tags(self, start_date: date, end_date: date) -> pd.DataFrame:
        result = await self.db.execute(
            select(
                CostRecord.provider,
                CostRecord.service,
                CostRecord.region,
                CostRecord.resource_id,
                CostRecord.tags,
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
            "provider", "service", "region", "resource_id", "tags", "amount_usd"
        ])
        df["amount_usd"] = df["amount_usd"].astype(float)
        return df

    def _empty_report(self, required: list[str]) -> dict:
        return {
            "summary": {
                "overall_compliance_pct": 0,
                "compliant_resources": 0,
                "total_resources": 0,
                "untagged_cost_usd": 0,
                "total_cost_usd": 0,
            },
            "by_tag": {tag: {"compliant_count": 0, "total_count": 0, "compliance_pct": 0} for tag in required},
            "top_non_compliant": [],
            "required_tags": required,
        }
