"""
Budget — spending limits defined per org with optional scope filters.
Supports monthly/quarterly/annual periods and scoping by provider/service/team tag.
"""
import enum
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, Enum, Float, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class BudgetPeriod(str, enum.Enum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"


class Budget(Base):
    __tablename__ = "budgets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False)
    period: Mapped[BudgetPeriod] = mapped_column(Enum(BudgetPeriod), default=BudgetPeriod.MONTHLY)

    # Optional scope filters (null = applies to everything)
    provider: Mapped[str | None] = mapped_column(String(20))      # aws | azure | gcp
    service: Mapped[str | None] = mapped_column(String(120))      # specific service
    team_tag: Mapped[str | None] = mapped_column(String(80))      # tags["team"] value

    # Alert thresholds (percentage of budget)
    alert_at_50: Mapped[bool] = mapped_column(Boolean, default=True)
    alert_at_80: Mapped[bool] = mapped_column(Boolean, default=True)
    alert_at_100: Mapped[bool] = mapped_column(Boolean, default=True)

    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="budgets")

    def __repr__(self) -> str:
        return f"<Budget {self.name} ${self.amount_usd}/{self.period}>"
