"""
CloudAccount — represents a connected cloud provider account/subscription/project.
Credentials are stored encrypted (AES-256 via cryptography lib) — never in plain text.
One organization can have multiple accounts across different providers.
"""
import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class CloudProvider(str, enum.Enum):
    AWS = "aws"
    AZURE = "azure"
    GCP = "gcp"


class CloudAccount(Base):
    __tablename__ = "cloud_accounts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[CloudProvider] = mapped_column(Enum(CloudProvider), nullable=False)

    # Provider-specific identifiers
    account_id: Mapped[str | None] = mapped_column(String(255))    # AWS account ID
    subscription_id: Mapped[str | None] = mapped_column(String(255))  # Azure subscription
    project_id: Mapped[str | None] = mapped_column(String(255))    # GCP project

    # Encrypted credential blob (JSON, AES-256)
    credentials_encrypted: Mapped[str | None] = mapped_column(Text)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    organization: Mapped["Organization"] = relationship(back_populates="cloud_accounts")
    cost_records: Mapped[list["CostRecord"]] = relationship(back_populates="cloud_account")
    recommendations: Mapped[list["Recommendation"]] = relationship(back_populates="cloud_account")

    def __repr__(self) -> str:
        return f"<CloudAccount {self.provider}:{self.name}>"
