"""
Alert — triggered by anomaly detection or budget threshold breaches.
Persisted for audit trail and dashboard display.
"""
import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class AlertType(str, enum.Enum):
    ANOMALY = "anomaly"           # Unusual spend spike detected
    BUDGET_50 = "budget_50"       # Budget 50% consumed
    BUDGET_80 = "budget_80"       # Budget 80% consumed
    BUDGET_100 = "budget_100"     # Budget exceeded
    FORECAST_OVERRUN = "forecast_overrun"  # Forecast predicts budget overrun


class AlertSeverity(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alert_type: Mapped[AlertType] = mapped_column(Enum(AlertType), nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(Enum(AlertSeverity), nullable=False)

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)

    # Context data
    provider: Mapped[str | None] = mapped_column(String(20))
    service: Mapped[str | None] = mapped_column(String(120))
    amount_usd: Mapped[float | None] = mapped_column(Float)      # amount that triggered alert
    expected_usd: Mapped[float | None] = mapped_column(Float)    # expected baseline
    deviation_pct: Mapped[float | None] = mapped_column(Float)   # % deviation from baseline

    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    notified_webhook: Mapped[bool] = mapped_column(Boolean, default=False)

    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )

    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="alerts")

    def __repr__(self) -> str:
        return f"<Alert {self.alert_type} [{self.severity}] {self.title[:40]}>"
