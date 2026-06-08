"""Recommendations and tagging compliance endpoints."""
import uuid
from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select, and_

from app.api.deps import CurrentUser, DB
from app.analytics.recommendations import RecommendationEngine
from app.analytics.tagging import TaggingComplianceEngine
from app.models.recommendation import Recommendation, RecommendationStatus
from app.schemas.recommendation import RecommendationResponse, RecommendationUpdate, RecommendationsSummary

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


@router.get("", response_model=list[RecommendationResponse])
async def list_recommendations(
    current_user: CurrentUser,
    db: DB,
    status_filter: RecommendationStatus | None = Query(default=RecommendationStatus.OPEN),
    provider: str | None = Query(default=None),
    min_saving: float = Query(default=0.0, description="Minimum monthly saving in USD"),
) -> list[RecommendationResponse]:
    """List cost-saving recommendations, sorted by potential saving."""
    conditions = [Recommendation.org_id == current_user.org_id]
    if status_filter:
        conditions.append(Recommendation.status == status_filter)
    if provider:
        conditions.append(Recommendation.provider == provider)
    if min_saving > 0:
        conditions.append(Recommendation.estimated_saving_usd >= min_saving)

    result = await db.execute(
        select(Recommendation)
        .where(and_(*conditions))
        .order_by(Recommendation.estimated_saving_usd.desc())
    )
    return [RecommendationResponse.model_validate(r) for r in result.scalars().all()]


@router.get("/summary", response_model=RecommendationsSummary)
async def get_recommendations_summary(current_user: CurrentUser, db: DB) -> RecommendationsSummary:
    """Aggregate savings summary for the dashboard widget."""
    result = await db.execute(
        select(Recommendation).where(
            Recommendation.org_id == current_user.org_id,
            Recommendation.status == RecommendationStatus.OPEN,
        )
    )
    recs = result.scalars().all()

    by_type: dict[str, float] = {}
    by_provider: dict[str, float] = {}
    for r in recs:
        by_type[r.rec_type.value] = by_type.get(r.rec_type.value, 0) + r.estimated_saving_usd
        by_provider[r.provider] = by_provider.get(r.provider, 0) + r.estimated_saving_usd

    return RecommendationsSummary(
        total_open=len(recs),
        total_saving_usd=round(sum(r.estimated_saving_usd for r in recs), 2),
        by_type=by_type,
        by_provider=by_provider,
    )


@router.patch("/{rec_id}", response_model=RecommendationResponse)
async def update_recommendation(
    rec_id: uuid.UUID,
    payload: RecommendationUpdate,
    current_user: CurrentUser,
    db: DB,
) -> RecommendationResponse:
    """Accept, dismiss, or mark a recommendation as implemented."""
    result = await db.execute(
        select(Recommendation).where(
            Recommendation.id == rec_id,
            Recommendation.org_id == current_user.org_id,
        )
    )
    rec = result.scalar_one_or_none()
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found")

    if payload.status is not None:
        rec.status = payload.status
    return RecommendationResponse.model_validate(rec)


@router.post("/refresh", status_code=status.HTTP_202_ACCEPTED)
async def refresh_recommendations(current_user: CurrentUser, db: DB) -> dict:
    """Regenerate all recommendations for the current org."""
    engine = RecommendationEngine(db, current_user.org_id)
    recs = await engine.generate_and_save()
    return {"generated": len(recs)}


@router.get("/tagging-compliance")
async def get_tagging_compliance(
    current_user: CurrentUser,
    db: DB,
    required_tags: str = Query(
        default="team,environment,cost-center",
        description="Comma-separated list of required tag keys"
    ),
    lookback_days: int = Query(default=30, ge=7, le=90),
) -> dict:
    """
    Tagging compliance report.
    Returns overall score and top non-compliant resources by cost.
    Essential for cost allocation and GDPR data lineage.
    """
    tags = [t.strip() for t in required_tags.split(",") if t.strip()]
    engine = TaggingComplianceEngine(db, current_user.org_id)
    return await engine.get_compliance_report(tags, lookback_days)
