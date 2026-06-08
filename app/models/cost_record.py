"""
CostRecord — the core time-series table.
One row = one day of spend for a specific service/region combination.
Normalized across all cloud providers into a unified schema.

Design decisions:
- Granularity at daily level (hourly is too much data for MVP, monthly is too coarse for anomaly detection)
- All amounts stored in USD (conversion at ingestion time)
- Tags stored as JSONB for flexible querying without schema changes
- Indexes on (account_id, date) and (org_id, date) for the most common query patterns
"""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, Float, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class CostRecord(Base):
    __tablename__ = "cost_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_accounts.id", ondelete="CASCADE"), nullable=False
    )

    # Time dimension
    date: Mapped[date] = mapped_column(Date, nullable=False)

    # Cloud dimensions (normalized names across providers)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)   # aws | azure | gcp
    service: Mapped[str] = mapped_column(String(120), nullable=False)   # EC2, Virtual Machines, Compute Engine...
    region: Mapped[str] = mapped_column(String(80), nullable=False)     # us-east-1, westeurope, europe-west1...
    resource_id: Mapped[str | None] = mapped_column(String(255))        # specific resource ARN/ID

    # Cost dimensions
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False)
    amount_original: Mapped[float | None] = mapped_column(Float)        # original currency
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    usage_quantity: Mapped[float | None] = mapped_column(Float)
    usage_unit: Mapped[str | None] = mapped_column(String(50))          # Hrs, GB-Mo, Requests...

    # Tagging (flexible JSONB — no migrations needed for new tag keys)
    tags: Mapped[dict] = mapped_column(JSONB, default=dict)             # {"team": "platform", "env": "prod"}

    # Ingestion metadata
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    cloud_account: Mapped["CloudAccount"] = relationship(back_populates="cost_records")

    # Unique constraint required for UPSERT (ON CONFLICT)
    # Composite indexes for query performance
    __table_args__ = (
        UniqueConstraint("account_id", "date", "provider", "service", "region", name="uq_cost_record_key"),
        Index("ix_cost_records_org_date", "org_id", "date"),
        Index("ix_cost_records_account_date", "account_id", "date"),
        Index("ix_cost_records_provider_service", "provider", "service"),
        Index("ix_cost_records_tags", "tags", postgresql_using="gin"),
    )

    def __repr__(self) -> str:
        return f"<CostRecord {self.provider}:{self.service} {self.date} ${self.amount_usd:.2f}>"
