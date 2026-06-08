"""
Alert endpoints — list, read, mark as read.
"""
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select, and_

from app.api.deps import CurrentUser, DB
from app.analytics.anomaly import AnomalyDetector
from app.models.alert import Alert, AlertSeverity, AlertType
from app.schemas.alert import AlertResponse, AlertUpdate

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertResponse])
async def list_alerts(
    current_user: CurrentUser,
    db: DB,
    unread_only: bool = Query(default=False),
    severity: AlertSeverity | None = Query(default=None),
    alert_type: AlertType | None = Query(default=None),
    limit: int = Query(default=50, le=200),
) -> list[AlertResponse]:
    """List alerts for the current organization, newest first."""
    conditions = [Alert.org_id == current_user.org_id]
    if unread_only:
        conditions.append(Alert.is_read == False)
    if severity:
        conditions.append(Alert.severity == severity)
    if alert_type:
        conditions.append(Alert.alert_type == alert_type)

    result = await db.execute(
        select(Alert)
        .where(and_(*conditions))
        .order_by(Alert.triggered_at.desc())
        .limit(limit)
    )
    return [AlertResponse.model_validate(a) for a in result.scalars().all()]


@router.patch("/{alert_id}", response_model=AlertResponse)
async def update_alert(
    alert_id: uuid.UUID,
    payload: AlertUpdate,
    current_user: CurrentUser,
    db: DB,
) -> AlertResponse:
    """Mark alert as read/unread."""
    result = await db.execute(
        select(Alert).where(
            Alert.id == alert_id,
            Alert.org_id == current_user.org_id,
        )
    )
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    if payload.is_read is not None:
        alert.is_read = payload.is_read
    return AlertResponse.model_validate(alert)


@router.post("/detect", status_code=status.HTTP_202_ACCEPTED)
async def run_anomaly_detection(
    current_user: CurrentUser,
    db: DB,
    target_date: date = Query(default=None),
) -> dict:
    """
    Manually trigger anomaly detection for a specific date.
    Useful for backfilling or testing. Returns count of anomalies found.
    """
    if not target_date:
        target_date = date.today() - timedelta(days=1)

    detector = AnomalyDetector(db, current_user.org_id)
    alerts = await detector.detect_and_save(target_date)
    return {"anomalies_found": len(alerts), "date": str(target_date)}


@router.get("/unread-count")
async def get_unread_count(current_user: CurrentUser, db: DB) -> dict:
    """Badge count for the notification bell in the UI."""
    result = await db.execute(
        select(Alert).where(
            Alert.org_id == current_user.org_id,
            Alert.is_read == False,
        )
    )
    return {"unread": len(result.scalars().all())}
