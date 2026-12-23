"""Database models and initialization for GuatX-Code"""

import logging
from datetime import datetime
from typing import Optional
from sqlalchemy import (
    create_engine, Column, String, ForeignKey, Text, Boolean,
    DateTime, Integer, Float, Index, text
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from pydantic import BaseModel, EmailStr
import uuid

from .config import Config

logger = logging.getLogger(__name__)

# Database setup
is_sqlite = "sqlite" in Config.DATABASE_URL
connect_args = {"check_same_thread": False} if is_sqlite else {}
engine = create_engine(Config.DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


# ========================================================
# Pydantic Models (API Request/Response)
# ========================================================

class RegisterUserRequest(BaseModel):
    email: EmailStr
    password: str
    is_admin: bool = False


class UserUpdateRequest(BaseModel):
    is_admin: Optional[bool] = None
    password: Optional[str] = None


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


class DocumentUploadResponse(BaseModel):
    id: str
    filename: str
    file_type: str
    file_size: int
    indexed: bool
    chunk_count: int = 0


class SearchRequest(BaseModel):
    query: str
    k: int = 5


# ========================================================
# SQLAlchemy Models
# ========================================================

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")
    documents = relationship("Document", back_populates="user", cascade="all, delete-orphan")
    chat_sessions = relationship("ChatSession", back_populates="user", cascade="all, delete-orphan")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id = Column(String, primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token = Column(String, unique=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="refresh_tokens")


class SystemConfig(Base):
    __tablename__ = "system_config"
    key = Column(String, primary_key=True, index=True)
    value = Column(String, nullable=False)


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    session_id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    title = Column(String, default="New Chat")
    is_workspace = Column(Boolean, default=False)  # True = can execute commands, False = chat only
    workspace_path = Column(String, nullable=True)  # Working directory for workspace sessions
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="chat_sessions")
    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan")
    executions = relationship("CommandExecution", back_populates="session", cascade="all, delete-orphan")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(String, primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    session_id = Column(String, ForeignKey("chat_sessions.session_id", ondelete="CASCADE"), index=True)
    role = Column(String, nullable=False)  # user, assistant, system
    content = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)

    session = relationship("ChatSession", back_populates="messages")

    __table_args__ = (
        Index('idx_chat_message_session_timestamp', 'session_id', 'timestamp'),
    )


class Document(Base):
    __tablename__ = "documents"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    filename = Column(String, nullable=False)
    original_name = Column(String, nullable=False)
    file_type = Column(String, nullable=False)
    file_size = Column(Integer, default=0)
    upload_date = Column(DateTime, default=datetime.utcnow)
    indexed = Column(Boolean, default=False)
    chunk_count = Column(Integer, default=0)

    user = relationship("User", back_populates="documents")
    chunks = relationship("DocumentChunk", back_populates="document", cascade="all, delete-orphan")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    embedding_id = Column(String)  # Reference to FAISS vector ID

    document = relationship("Document", back_populates="chunks")

    __table_args__ = (
        Index('idx_chunk_document_index', 'document_id', 'chunk_index'),
    )


class CommandExecution(Base):
    __tablename__ = "command_executions"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = Column(String, ForeignKey("chat_sessions.session_id", ondelete="CASCADE"), index=True)
    command = Column(Text, nullable=False)
    output = Column(Text)
    error = Column(Text)
    return_code = Column(Integer)
    execution_time = Column(Float)
    timestamp = Column(DateTime, default=datetime.utcnow)

    session = relationship("ChatSession", back_populates="executions")


# ========================================================
# Database Initialization
# ========================================================

def get_db():
    """Dependency for getting database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def initialize_database():
    """Initialize database tables"""
    try:
        logger.info("Initializing database...")
        Base.metadata.create_all(bind=engine)

        # Run migrations for new columns (SQLite doesn't add columns with create_all)
        if is_sqlite:
            _run_migrations()

        logger.info("Database initialized successfully")
    except Exception as e:
        logger.critical(f"Failed to initialize database: {e}")
        raise


def _run_migrations():
    """Add missing columns to existing tables (for SQLite)"""
    from sqlalchemy import inspect
    inspector = inspect(engine)

    # Check chat_sessions table for new columns
    if 'chat_sessions' in inspector.get_table_names():
        columns = [c['name'] for c in inspector.get_columns('chat_sessions')]

        with engine.connect() as conn:
            # Add is_workspace column if missing
            if 'is_workspace' not in columns:
                logger.info("Adding is_workspace column to chat_sessions")
                conn.execute(text(
                    "ALTER TABLE chat_sessions ADD COLUMN is_workspace BOOLEAN DEFAULT 0"
                ))
                conn.commit()

            # Add workspace_path column if missing
            if 'workspace_path' not in columns:
                logger.info("Adding workspace_path column to chat_sessions")
                conn.execute(text(
                    "ALTER TABLE chat_sessions ADD COLUMN workspace_path VARCHAR"
                ))
                conn.commit()


def check_database():
    """Check database connectivity"""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        logger.info("Database connection successful")
        return True
    except Exception as e:
        logger.error(f"Database connection failed: {e}")
        return False
