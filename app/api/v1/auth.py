"""
Authentication endpoints.
POST /auth/register  — create org + admin user
POST /auth/login     — get JWT tokens
POST /auth/refresh   — refresh access token
GET  /auth/me        — current user info
"""
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DB
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.core.config import get_settings
from app.models.organization import Organization
from app.models.user import User, UserRole
from app.schemas.auth import (
    LoginRequest,
    OrganizationCreate,
    OrganizationResponse,
    RegisterRequest,
    TokenRefreshRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: DB) -> TokenResponse:
    """
    Register a new organization with its first admin user.
    One request bootstraps the entire tenant.
    """
    # Check slug uniqueness
    existing = await db.execute(
        select(Organization).where(Organization.slug == payload.organization.slug)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Organization slug '{payload.organization.slug}' already taken",
        )

    # Check email uniqueness
    existing_user = await db.execute(
        select(User).where(User.email == payload.user.email)
    )
    if existing_user.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    # Create org
    org = Organization(
        name=payload.organization.name,
        slug=payload.organization.slug,
        description=payload.organization.description,
    )
    db.add(org)
    await db.flush()  # get org.id before user creation

    # Create admin user
    user = User(
        org_id=org.id,
        email=payload.user.email,
        full_name=payload.user.full_name,
        hashed_password=hash_password(payload.user.password),
        role=UserRole.ADMIN,
    )
    db.add(user)
    await db.flush()

    logger.info("New organization registered: %s (admin: %s)", org.slug, user.email)

    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: DB) -> TokenResponse:
    result = await db.execute(
        select(User).where(User.email == payload.email).options(selectinload(User.organization))
    )
    user = result.scalar_one_or_none()

    # Constant-time comparison to prevent timing attacks
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )

    # Update last login
    user.last_login = datetime.now(timezone.utc)

    logger.info("User logged in: %s", user.email)

    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(payload: TokenRefreshRequest, db: DB) -> TokenResponse:
    try:
        token_data = decode_token(payload.refresh_token)
        if token_data.get("type") != "refresh":
            raise JWTError("Not a refresh token")
        user_id = token_data["sub"]
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(current_user)
