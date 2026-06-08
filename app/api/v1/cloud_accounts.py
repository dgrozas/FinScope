"""
Cloud account management endpoints.
Admins connect cloud accounts; viewers can only read.
"""
import uuid
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status, BackgroundTasks
from sqlalchemy import select

from app.api.deps import AdminUser, CurrentUser, DB
from app.models.cloud_account import CloudAccount
from app.schemas.cloud_account import CloudAccountCreate, CloudAccountResponse, CloudAccountUpdate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/cloud-accounts", tags=["cloud-accounts"])


@router.get("", response_model=list[CloudAccountResponse])
async def list_accounts(current_user: CurrentUser, db: DB) -> list[CloudAccountResponse]:
    """List all cloud accounts for the current organization."""
    result = await db.execute(
        select(CloudAccount)
        .where(CloudAccount.org_id == current_user.org_id)
        .order_by(CloudAccount.provider, CloudAccount.name)
    )
    return [CloudAccountResponse.model_validate(a) for a in result.scalars().all()]


@router.post("", response_model=CloudAccountResponse, status_code=status.HTTP_201_CREATED)
async def create_account(
    payload: CloudAccountCreate,
    current_user: AdminUser,
    db: DB,
    background_tasks: BackgroundTasks,
) -> CloudAccountResponse:
    """
    Connect a new cloud account.
    Triggers an initial data ingestion in the background.
    Admin only.
    """
    account = CloudAccount(
        org_id=current_user.org_id,
        name=payload.name,
        provider=payload.provider,
        account_id=payload.account_id,
        subscription_id=payload.subscription_id,
        project_id=payload.project_id,
        # In production: encrypt payload.credentials before storing
        credentials_encrypted=None,
    )
    db.add(account)
    await db.flush()

    # Trigger initial ingestion immediately (last 30 days)
    background_tasks.add_task(_trigger_initial_sync, str(account.id))
    logger.info("Cloud account created: %s (%s)", account.name, account.provider)

    return CloudAccountResponse.model_validate(account)


@router.patch("/{account_id}", response_model=CloudAccountResponse)
async def update_account(
    account_id: uuid.UUID,
    payload: CloudAccountUpdate,
    current_user: AdminUser,
    db: DB,
) -> CloudAccountResponse:
    """Update a cloud account's name, credentials, or active status. Admin only."""
    result = await db.execute(
        select(CloudAccount).where(
            CloudAccount.id == account_id,
            CloudAccount.org_id == current_user.org_id,
        )
    )
    account = result.scalar_one_or_none()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    if payload.name is not None:
        account.name = payload.name
    if payload.is_active is not None:
        account.is_active = payload.is_active

    return CloudAccountResponse.model_validate(account)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    account_id: uuid.UUID,
    current_user: AdminUser,
    db: DB,
) -> None:
    """Remove a cloud account and all its associated data. Admin only."""
    result = await db.execute(
        select(CloudAccount).where(
            CloudAccount.id == account_id,
            CloudAccount.org_id == current_user.org_id,
        )
    )
    account = result.scalar_one_or_none()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    await db.delete(account)


@router.post("/{account_id}/sync", status_code=status.HTTP_202_ACCEPTED)
async def trigger_sync(
    account_id: uuid.UUID,
    current_user: AdminUser,
    db: DB,
    background_tasks: BackgroundTasks,
    days_back: int = 7,
) -> dict:
    """
    Manually trigger a cost data sync for a specific account.
    Returns 202 Accepted — sync runs in background.
    """
    result = await db.execute(
        select(CloudAccount).where(
            CloudAccount.id == account_id,
            CloudAccount.org_id == current_user.org_id,
        )
    )
    account = result.scalar_one_or_none()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    background_tasks.add_task(_trigger_initial_sync, str(account_id), days_back)
    return {"message": f"Sync triggered for account {account.name}", "days_back": days_back}


async def _trigger_initial_sync(account_id: str, days_back: int = 30) -> None:
    """Background task: enqueue Celery ingestion job."""
    try:
        from app.workers.tasks import ingest_account
        ingest_account.delay(account_id, days_back)
        logger.info("Celery task enqueued: ingest_account(%s)", account_id)
    except Exception as exc:
        logger.error("Failed to enqueue ingestion for %s: %s", account_id, exc)
