import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.alert import AlertSeverity, AlertType


class AlertResponse(BaseModel):
    id: uuid.UUID
    alert_type: AlertType
    severity: AlertSeverity
    title: str
    description: str
    provider: str | None
    service: str | None
    amount_usd: float | None
    expected_usd: float | None
    deviation_pct: float | None
    is_read: bool
    triggered_at: datetime

    model_config = {"from_attributes": True}


class AlertUpdate(BaseModel):
    is_read: bool | None = None
