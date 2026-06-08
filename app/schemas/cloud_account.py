import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.cloud_account import CloudProvider


class CloudAccountCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    provider: CloudProvider
    account_id: str | None = None
    subscription_id: str | None = None
    project_id: str | None = None
    # Raw credentials — encrypted before storage, never returned
    credentials: dict | None = None


class CloudAccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    credentials: dict | None = None
    is_active: bool | None = None


class CloudAccountResponse(BaseModel):
    id: uuid.UUID
    name: str
    provider: CloudProvider
    account_id: str | None
    subscription_id: str | None
    project_id: str | None
    is_active: bool
    last_synced_at: datetime | None
    sync_error: str | None
    created_at: datetime

    model_config = {"from_attributes": True}
