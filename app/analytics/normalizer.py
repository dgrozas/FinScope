"""
ETL Normalizer — transforms raw CostDataPoint objects into CostRecord DB rows.
Handles currency conversion, deduplication, and batch upsert.

Design: upsert on (account_id, date, provider, service, region, resource_id)
so re-running ingestion is idempotent (safe to retry without duplicates).
"""
import logging
import uuid
from datetime import date

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import CostDataPoint
from app.models.cost_record import CostRecord

logger = logging.getLogger(__name__)

# Simplified USD conversion rates (in production: fetch from an FX API)
FX_RATES_TO_USD = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "JPY": 0.0067,
}


class CostNormalizer:
    """
    Converts raw connector output into DB records.
    Batches inserts for performance and uses PostgreSQL UPSERT to avoid duplicates.
    """

    BATCH_SIZE = 500

    def __init__(self, db: AsyncSession, org_id: uuid.UUID, account_id: uuid.UUID):
        self.db = db
        self.org_id = org_id
        self.account_id = account_id

    async def process(self, data_points: list[CostDataPoint]) -> int:
        """
        Normalize and persist a list of cost data points.
        Returns the number of records inserted/updated.
        """
        if not data_points:
            return 0

        records = [self._to_record(dp) for dp in data_points]
        total = 0

        # Process in batches to avoid memory pressure
        for i in range(0, len(records), self.BATCH_SIZE):
            batch = records[i:i + self.BATCH_SIZE]
            await self._upsert_batch(batch)
            total += len(batch)
            logger.debug("Upserted batch %d/%d records", total, len(records))

        logger.info(
            "Normalizer: processed %d records for account %s",
            total, self.account_id
        )
        return total

    def _to_record(self, dp: CostDataPoint) -> dict:
        """Convert a CostDataPoint to a dict for bulk insert."""
        amount_usd = self._to_usd(dp.amount_usd, dp.currency)
        if dp.amount_original is None:
            amount_original = dp.amount_usd
        else:
            amount_original = dp.amount_original

        return {
            "id": uuid.uuid4(),
            "org_id": self.org_id,
            "account_id": self.account_id,
            "date": dp.date,
            "provider": dp.provider,
            "service": dp.service,
            "region": dp.region,
            "resource_id": dp.resource_id,
            "amount_usd": amount_usd,
            "amount_original": amount_original,
            "currency": dp.currency,
            "usage_quantity": dp.usage_quantity,
            "usage_unit": dp.usage_unit,
            "tags": dp.tags or {},
        }

    async def _upsert_batch(self, records: list[dict]) -> None:
        """
        PostgreSQL ON CONFLICT DO UPDATE — idempotent upsert.
        Conflict key: (account_id, date, provider, service, region).
        On conflict: update amount and tags (later data is more accurate).
        """
        stmt = insert(CostRecord).values(records)
        stmt = stmt.on_conflict_do_update(
            index_elements=["account_id", "date", "provider", "service", "region"],
            set_={
                "amount_usd": stmt.excluded.amount_usd,
                "amount_original": stmt.excluded.amount_original,
                "tags": stmt.excluded.tags,
                "usage_quantity": stmt.excluded.usage_quantity,
            },
        )
        await self.db.execute(stmt)

    def _to_usd(self, amount: float, currency: str) -> float:
        """Convert amount to USD using static rates."""
        rate = FX_RATES_TO_USD.get(currency.upper(), 1.0)
        return round(amount * rate, 6)
