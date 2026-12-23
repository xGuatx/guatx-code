"""Authentication module with JWT tokens"""

import logging
import hashlib
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
import bcrypt
import jwt
import uuid
from sqlalchemy.orm import Session

from .config import Config
from .database import User, RefreshToken, get_db

logger = logging.getLogger(__name__)

# Security configuration
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/token")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash"""
    try:
        return bcrypt.checkpw(
            plain_password.encode('utf-8')[:72],  # same truncation as get_password_hash
            hashed_password.encode('utf-8')
        )
    except Exception as e:
        logger.error(f"Password verification error: {e}")
        return False


def get_password_hash(password: str) -> str:
    """Hash a password using bcrypt"""
    # Truncate to 72 bytes (bcrypt limit)
    password_bytes = password.encode('utf-8')[:72]
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password_bytes, salt)
    return hashed.decode('utf-8')


def create_access_token(user_id: str, expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT access token"""
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=Config.ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode = {
        "sub": user_id,
        "exp": expire,
        "type": "access",
        "jti": str(uuid.uuid4())
    }
    return jwt.encode(to_encode, Config.SECRET_KEY, algorithm=Config.ALGORITHM)


def create_refresh_token(user_id: str, expires_delta: Optional[timedelta] = None) -> tuple:
    """
    Create a JWT refresh token and its hash.

    Returns:
        Tuple of (token, hashed_token)
    """
    expire = datetime.utcnow() + (expires_delta or timedelta(days=Config.REFRESH_TOKEN_EXPIRE_DAYS))
    to_encode = {
        "sub": user_id,
        "exp": expire,
        "type": "refresh",
        "jti": str(uuid.uuid4())  # unique even for two logins in the same second
    }
    token = jwt.encode(to_encode, Config.SECRET_KEY, algorithm=Config.ALGORITHM)
    # Use SHA256 for token hashing (faster than bcrypt for tokens)
    hashed_token = hashlib.sha256(token.encode()).hexdigest()
    return token, hashed_token


def decode_token(token: str, token_type: str = "access") -> dict:
    """Decode and validate a JWT token of the given type"""
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=[Config.ALGORITHM])
        if payload.get("type") != token_type:
            raise jwt.InvalidTokenError("Wrong token type")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired"
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token"
        )


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:
    """Get the current authenticated user from token"""
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")

        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token payload"
            )

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found"
            )

        return user

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Authentication error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed"
        )


async def get_current_admin(
    user: User = Depends(get_current_user)
) -> User:
    """Verify that the current user is an admin"""
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return user


def verify_websocket_token(token: str, db: Session) -> Optional[User]:
    """Verify token for WebSocket connections (no Depends)"""
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            return None
        return db.query(User).filter(User.id == user_id).first()
    except Exception:
        return None


def create_admin_user(db: Session) -> User:
    """Create the default admin user if it doesn't exist"""
    existing = db.query(User).filter(User.email == Config.ADMIN_EMAIL).first()
    if existing:
        logger.info(f"Admin user already exists: {Config.ADMIN_EMAIL}")
        return existing

    hashed_password = get_password_hash(Config.ADMIN_PASSWORD)
    admin = User(
        id=str(uuid.uuid4()),
        email=Config.ADMIN_EMAIL,
        hashed_password=hashed_password,
        is_admin=True
    )
    db.add(admin)
    db.commit()
    logger.info(f"Admin user created: {Config.ADMIN_EMAIL}")
    return admin


def purge_old_refresh_tokens(db: Session):
    """Remove refresh tokens older than expiry period"""
    try:
        expiry_date = datetime.utcnow() - timedelta(days=Config.REFRESH_TOKEN_EXPIRE_DAYS)
        deleted = db.query(RefreshToken).filter(
            RefreshToken.created_at < expiry_date
        ).delete()
        db.commit()
        if deleted:
            logger.info(f"Purged {deleted} expired refresh tokens")
    except Exception as e:
        db.rollback()
        logger.error(f"Error purging refresh tokens: {e}")


def authenticate_user(db: Session, email: str, password: str) -> Optional[User]:
    """Authenticate user with email and password"""
    user = db.query(User).filter(User.email == email).first()
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user
