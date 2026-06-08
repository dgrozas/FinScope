import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.recommendation import RecommendationStatus, RecommendationType


class RecommendationResponse(BaseModel):
    id: uuid.UUID
    rec_type: RecommendationType
    status: RecommendationStatus
    title: str
    description: str
    provider: str
    service: str
    resource_id: str | None
    region: str | None
    current_monthly_cost: float
    estimated_saving_usd: float
    saving_pct: float
    action: str | None
    generated_at: datetime

    model_config = {"from_attributes": True}


class RecommendationUpdate(BaseModel):
    status: RecommendationStatus | None = None


class RecommendationsSummary(BaseModel):
    total_open: int
    total_saving_usd: float    # total monthly saving if all implemented
    by_type: dict[str, float]  # type -> saving
    by_provider: dict[str, float]
