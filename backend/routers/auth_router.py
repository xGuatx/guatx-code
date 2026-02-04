"""Authentication API router"""

import logging
from datetime import datetime, timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
import uuid
from pydantic import BaseModel

from ..database import (
    User, RefreshToken, ChatSession, ChatMessage,
    RegisterUserRequest, UserUpdateRequest, get_db
)
import hashlib
from ..auth import (
    get_current_user, get_current_admin, get_password_hash,
    create_access_token, create_refresh_token, authenticate_user,
    purge_old_refresh_tokens, decode_token
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: str
    email: str
    is_admin: bool


class StatsResponse(BaseModel):
    total_users: int
    total_sessions: int
    active_sessions: int
    total_messages: int


@router.post("/token", response_model=TokenResponse)
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    """Login and get access + refresh tokens"""
    purge_old_refresh_tokens(db)

    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        logger.warning(f"Failed login attempt for: {form_data.username}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials"
        )

    try:
        # Create tokens
        access_token = create_access_token(user.id)
        refresh_token, hashed_refresh = create_refresh_token(user.id)

        # Store refresh token
        db_refresh = RefreshToken(
            user_id=user.id,
            token=hashed_refresh
        )
        db.add(db_refresh)
        db.commit()

        logger.info(f"User logged in: {user.email}")
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token
        )

    except Exception as e:
        db.rollback()
        logger.error(f"Login error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication error"
        )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(refresh_token: str, db: Session = Depends(get_db)):
    """Refresh access token using refresh token"""
    purge_old_refresh_tokens(db)

    try:
        payload = decode_token(refresh_token)
        user_id = payload.get("sub")

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found"
            )

        # Verify refresh token exists (using SHA256 hash comparison)
        stored_tokens = db.query(RefreshToken).filter(
            RefreshToken.user_id == user.id
        ).all()

        token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
        valid = any(t.token == token_hash for t in stored_tokens)
        if not valid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token"
            )

        # Delete old tokens and create new ones
        db.query(RefreshToken).filter(RefreshToken.user_id == user.id).delete()

        new_access = create_access_token(user.id)
        new_refresh, hashed_refresh = create_refresh_token(user.id)

        db.add(RefreshToken(user_id=user.id, token=hashed_refresh))
        db.commit()

        return TokenResponse(
            access_token=new_access,
            refresh_token=new_refresh
        )

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Refresh token error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token"
        )


@router.post("/logout")
async def logout(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Logout and revoke all refresh tokens"""
    try:
        db.query(RefreshToken).filter(RefreshToken.user_id == user.id).delete()
        db.commit()
        logger.info(f"User logged out: {user.email}")
        return {"message": "Logged out successfully"}
    except Exception as e:
        db.rollback()
        logger.error(f"Logout error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Logout failed"
        )


@router.get("/me", response_model=UserResponse)
async def get_me(user: User = Depends(get_current_user)):
    """Get current user info"""
    return UserResponse(
        id=user.id,
        email=user.email,
        is_admin=user.is_admin
    )


# ========================================================
# Admin endpoints
# ========================================================

@router.get("/admin/users", response_model=List[UserResponse])
async def list_users(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """List all users (admin only)"""
    users = db.query(User).all()
    return [
        UserResponse(id=u.id, email=u.email, is_admin=u.is_admin)
        for u in users
    ]


@router.post("/admin/users", response_model=UserResponse)
async def create_user(
    request: RegisterUserRequest,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Create a new user (admin only)"""
    existing = db.query(User).filter(User.email == request.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )

    if len(request.password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters"
        )

    new_user = User(
        id=str(uuid.uuid4()),
        email=request.email,
        hashed_password=get_password_hash(request.password),
        is_admin=request.is_admin
    )
    db.add(new_user)
    db.commit()

    logger.info(f"User created by admin: {request.email}")
    return UserResponse(
        id=new_user.id,
        email=new_user.email,
        is_admin=new_user.is_admin
    )


@router.patch("/admin/users/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    request: UserUpdateRequest,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Update a user (admin only)"""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    if request.is_admin is not None:
        user.is_admin = request.is_admin

    if request.password:
        if len(request.password) < 8:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password must be at least 8 characters"
            )
        user.hashed_password = get_password_hash(request.password)

    db.commit()
    logger.info(f"User updated by admin: {user.email}")

    return UserResponse(
        id=user.id,
        email=user.email,
        is_admin=user.is_admin
    )


@router.delete("/admin/users/{user_id}")
async def delete_user(
    user_id: str,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Delete a user (admin only)"""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    if user.id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete yourself"
        )

    db.delete(user)
    db.commit()
    logger.info(f"User deleted by admin: {user.email}")

    return {"message": f"User {user.email} deleted"}


@router.get("/admin/stats", response_model=StatsResponse)
async def get_stats(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Get system statistics (admin only)"""
    total_users = db.query(User).count()
    total_sessions = db.query(ChatSession).count()
    total_messages = db.query(ChatMessage).count()

    yesterday = datetime.utcnow() - timedelta(days=1)
    active_sessions = db.query(ChatSession).filter(
        ChatSession.updated_at > yesterday
    ).count()

    return StatsResponse(
        total_users=total_users,
        total_sessions=total_sessions,
        active_sessions=active_sessions,
        total_messages=total_messages
    )
