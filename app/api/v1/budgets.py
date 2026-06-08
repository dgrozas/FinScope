"""Budget management endpoints."""
import uuid
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select, and_

from app.api.deps import AdminUser, CurrentUser, DB
from app.analytics.budget_checker import BudgetChecker
from app.models.budget import Budget
from app.schemas.budget import BudgetCreate, BudgetResponse, BudgetStatus, BudgetUpdate

router = APIRouter(prefix="/budgets", tags=["budgets"])


@router.get("", response_model=list[BudgetResponse])
async def list_budgets(current_user: CurrentUser, db: DB) -> list[BudgetResponse]:
    result = await db.execute(
        select(Budget)
        .where(Budget.org_id == current_user.org_id)
        .order_by(Budget.created_at.desc())
    )
    return [BudgetResponse.model_validate(b) for b in result.scalars().all()]


@router.post("", response_model=BudgetResponse, status_code=status.HTTP_201_CREATED)
async def create_budget(
    payload: BudgetCreate,
    current_user: AdminUser,
    db: DB,
) -> BudgetResponse:
    budget = Budget(org_id=current_user.org_id, **payload.model_dump())
    db.add(budget)
    await db.flush()
    return BudgetResponse.model_validate(budget)


@router.get("/{budget_id}/status", response_model=BudgetStatus)
async def get_budget_status(
    budget_id: uuid.UUID,
    current_user: CurrentUser,
    db: DB,
) -> BudgetStatus:
    """Real-time budget consumption status with projected overage."""
    result = await db.execute(
        select(Budget).where(
            Budget.id == budget_id,
            Budget.org_id == current_user.org_id,
        )
    )
    budget = result.scalar_one_or_none()
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")

    checker = BudgetChecker(db, current_user.org_id)
    return await checker.get_budget_status(budget)


@router.get("/status/all", response_model=list[BudgetStatus])
async def get_all_budgets_status(current_user: CurrentUser, db: DB) -> list[BudgetStatus]:
    """Status for all active budgets — used by the dashboard budget widget."""
    result = await db.execute(
        select(Budget).where(
            Budget.org_id == current_user.org_id,
            Budget.is_active == True,
        )
    )
    budgets = result.scalars().all()
    checker = BudgetChecker(db, current_user.org_id)
    statuses = [await checker.get_budget_status(b) for b in budgets]
    return sorted(statuses, key=lambda s: s.consumed_pct, reverse=True)


@router.patch("/{budget_id}", response_model=BudgetResponse)
async def update_budget(
    budget_id: uuid.UUID,
    payload: BudgetUpdate,
    current_user: AdminUser,
    db: DB,
) -> BudgetResponse:
    result = await db.execute(
        select(Budget).where(
            Budget.id == budget_id,
            Budget.org_id == current_user.org_id,
        )
    )
    budget = result.scalar_one_or_none()
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")

    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(budget, field, value)
    return BudgetResponse.model_validate(budget)


@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_budget(budget_id: uuid.UUID, current_user: AdminUser, db: DB) -> None:
    result = await db.execute(
        select(Budget).where(
            Budget.id == budget_id,
            Budget.org_id == current_user.org_id,
        )
    )
    budget = result.scalar_one_or_none()
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")
    await db.delete(budget)
