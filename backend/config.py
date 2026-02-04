"""Configuration for GuatX-Code"""

import os
import logging
from pathlib import Path
from dotenv import load_dotenv
from typing import Optional, Any

# Load .env file
load_dotenv()

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


def get_env(name: str, default: Any = None, required: bool = False) -> Any:
    """Get environment variable with optional requirement check"""
    value = os.getenv(name, default)
    if required and not value:
        raise ValueError(f"Required environment variable {name} is not set")
    return value


def detect_first_model(ollama_url: str = "http://localhost:11434") -> str:
    """Detect the first available Ollama model"""
    import requests
    try:
        response = requests.get(f"{ollama_url}/api/tags", timeout=5)
        if response.status_code == 200:
            data = response.json()
            models = data.get("models", [])
            if models:
                return models[0]["name"]
    except Exception:
        pass
    return "llama3.2"  # Fallback default


class Config:
    """Unified configuration class"""

    # Application
    DEBUG: bool = get_env("DEBUG", "false").lower() in ("true", "1", "yes")
    APP_NAME: str = "GuatX-Code"
    VERSION: str = "1.0.0"

    # Paths
    BASE_DIR: Path = Path(__file__).parent.parent
    DATA_DIR: Path = BASE_DIR / "data"
    FAISS_INDEX_PATH: Path = DATA_DIR / "faiss_index"
    DOCUMENTS_PATH: Path = DATA_DIR / "documents"
    SESSIONS_PATH: Path = DATA_DIR / "sessions"

    # Database
    DATABASE_URL: str = get_env("DATABASE_URL", f"sqlite:///{DATA_DIR}/guatx.db")

    # JWT Authentication
    SECRET_KEY: str = get_env("SECRET_KEY", "change-this-secret-key-in-production")
    ALGORITHM: str = get_env("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(get_env("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
    REFRESH_TOKEN_EXPIRE_DAYS: int = int(get_env("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

    # Admin
    ADMIN_EMAIL: str = get_env("ADMIN_EMAIL", "admin@guatx.local")
    ADMIN_PASSWORD: str = get_env("ADMIN_PASSWORD", "changeme")

    # LLM Configuration
    LLM_BACKEND: str = get_env("LLM_BACKEND", "ollama")  # ollama or lmstudio
    OLLAMA_URL: str = get_env("OLLAMA_URL", "http://localhost:11434")
    LMSTUDIO_URL: str = get_env("LMSTUDIO_URL", "http://localhost:1234/v1")
    # Auto-detect first model if not specified
    _env_model = os.getenv("LLM_MODEL")
    LLM_MODEL: str = _env_model if _env_model else detect_first_model(OLLAMA_URL)
    LLM_TEMPERATURE: float = float(get_env("LLM_TEMPERATURE", "0.7"))

    # FAISS / Embeddings
    EMBEDDING_MODEL: str = get_env("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    CHUNK_SIZE: int = int(get_env("CHUNK_SIZE", "1000"))
    CHUNK_OVERLAP: int = int(get_env("CHUNK_OVERLAP", "100"))

    # Execution
    COMMAND_TIMEOUT: int = int(get_env("COMMAND_TIMEOUT", "120"))
    MAX_OUTPUT_LINES: int = int(get_env("MAX_OUTPUT_LINES", "200"))
    MAX_OUTPUT_CHARS: int = int(get_env("MAX_OUTPUT_CHARS", "50000"))

    # WebSocket
    WEBSOCKET_TIMEOUT: int = int(get_env("WEBSOCKET_TIMEOUT", "300"))
    MAX_ITERATIONS: int = int(get_env("MAX_ITERATIONS", "60"))

    # Context Management
    CONTEXT_WINDOW: int = int(get_env("CONTEXT_WINDOW", "8192"))
    CONTEXT_COMPRESSION_THRESHOLD: float = float(get_env("CONTEXT_COMPRESSION_THRESHOLD", "0.6"))

    @classmethod
    def ensure_directories(cls):
        """Create necessary directories if they don't exist"""
        for path in [cls.DATA_DIR, cls.FAISS_INDEX_PATH, cls.DOCUMENTS_PATH, cls.SESSIONS_PATH]:
            path.mkdir(parents=True, exist_ok=True)
            logger.info(f"Directory ensured: {path}")

    @classmethod
    def get(cls, key: str, default: Any = None) -> Any:
        """Get config value by key (for compatibility with dict-style access)"""
        # Support nested keys like "llm.model"
        if "." in key:
            parts = key.split(".")
            if parts[0] == "llm":
                mapping = {
                    "backend": cls.LLM_BACKEND,
                    "model": cls.LLM_MODEL,
                    "temperature": cls.LLM_TEMPERATURE,
                    "ollama_url": cls.OLLAMA_URL,
                    "lmstudio_url": cls.LMSTUDIO_URL,
                }
                return mapping.get(parts[1], default)
            elif parts[0] == "permissions":
                # Return empty for permission config (handled by PermissionManager)
                return default

        return getattr(cls, key.upper(), default)

    @classmethod
    def to_dict(cls) -> dict:
        """Export config as dictionary"""
        return {
            "app_name": cls.APP_NAME,
            "version": cls.VERSION,
            "debug": cls.DEBUG,
            "llm_backend": cls.LLM_BACKEND,
            "llm_model": cls.LLM_MODEL,
            "context_window": cls.CONTEXT_WINDOW,
        }


# Create singleton instance
config = Config()

# Ensure directories exist on import
Config.ensure_directories()
