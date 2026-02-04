"""FastAPI application entry point for GuatX-Code"""

import logging
import os
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse

from .config import Config
from .database import initialize_database, SessionLocal
from .auth import create_admin_user, get_current_user
from .routers import auth_router, chat_router, documents_router

# Configure logging
logging.basicConfig(
    level=logging.INFO if not Config.DEBUG else logging.DEBUG,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Find frontend dist directory
FRONTEND_DIR = None
possible_frontend_paths = [
    Path(__file__).parent / "frontend" / "dist",  # Installed package (backend/frontend/dist)
    Path(__file__).parent.parent / "frontend" / "dist",  # Development (../frontend/dist)
    Path("/app/frontend/dist"),  # Docker
]
for path in possible_frontend_paths:
    if path.exists() and (path / "index.html").exists():
        FRONTEND_DIR = path
        break


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events"""
    # Startup
    logger.info(f"Starting {Config.APP_NAME} v{Config.VERSION}")

    # Initialize database
    initialize_database()

    # Create admin user
    db = SessionLocal()
    try:
        create_admin_user(db)
    finally:
        db.close()

    if FRONTEND_DIR:
        logger.info(f"Serving frontend from: {FRONTEND_DIR}")
    else:
        logger.warning("Frontend not found. Run 'npm run build' in frontend/ directory")

    logger.info("Application startup complete")

    yield

    # Shutdown
    logger.info("Application shutting down")


# Create FastAPI app
app = FastAPI(
    title=Config.APP_NAME,
    version=Config.VERSION,
    description="Unified CLI and WebUI for LLM-powered system administration",
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth_router.router)
app.include_router(chat_router.router)
app.include_router(documents_router.router)


# Model selection endpoints
_current_model = None  # Cached model selection

@app.get("/api/models")
async def get_models(user=Depends(get_current_user)):
    """Get list of available LLM models"""
    global _current_model
    from .core.llm import LLMConnector

    try:
        llm = LLMConnector(Config)
        models = llm.list_models()

        # Default model from config or first available
        if not _current_model:
            _current_model = Config.LLM_MODEL

        return {
            "models": models if models else [Config.LLM_MODEL],
            "current": _current_model
        }
    except Exception as e:
        logger.error(f"Failed to list models: {e}")
        return {
            "models": [Config.LLM_MODEL],
            "current": _current_model or Config.LLM_MODEL
        }


@app.post("/api/models/select")
async def select_model(request: dict, user=Depends(get_current_user)):
    """Select the active LLM model"""
    global _current_model
    from .core.llm import LLMConnector

    model = request.get("model")
    if not model:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="Model name required")

    # Verify model exists
    try:
        llm = LLMConnector(Config)
        available = llm.list_models()
        if available and model not in available:
            from fastapi import HTTPException
            raise HTTPException(status_code=400, detail=f"Model '{model}' not found")
    except Exception:
        pass  # Allow setting model even if Ollama is unreachable

    _current_model = model
    Config.LLM_MODEL = model  # Update config for new connections
    logger.info(f"Model changed to: {model}")

    return {"message": f"Model set to {model}", "current": model}


@app.get("/health")
async def health():
    """Health check endpoint"""
    from .database import check_database
    from .core.llm import LLMConnector

    db_ok = check_database()

    llm_ok = False
    try:
        llm = LLMConnector(Config)
        llm_ok = llm.health_check()
    except Exception:
        pass

    return {
        "status": "healthy" if db_ok else "degraded",
        "database": "ok" if db_ok else "error",
        "llm": "ok" if llm_ok else "unavailable",
        "config": Config.to_dict()
    }


@app.get("/api/config")
async def get_config(user=Depends(get_current_user)):
    """Get application configuration (authenticated)"""
    return {
        "llm_backend": Config.LLM_BACKEND,
        "llm_model": Config.LLM_MODEL,
        "context_window": Config.CONTEXT_WINDOW,
        "supported_formats": list(documents_router.SUPPORTED_FORMATS.keys())
    }


# Mount static files for frontend assets (CSS, JS, images)
if FRONTEND_DIR:
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")


# Serve index.html for root and all non-API routes (SPA routing)
@app.get("/")
async def serve_root():
    """Serve the frontend application"""
    if FRONTEND_DIR and (FRONTEND_DIR / "index.html").exists():
        return FileResponse(FRONTEND_DIR / "index.html")

    # Fallback: show API info if no frontend
    return HTMLResponse(content=f"""
<!DOCTYPE html>
<html>
<head>
    <title>GuatX-Code</title>
    <style>
        body {{ font-family: system-ui; background: #1a1a2e; color: #eaeaea;
               display: flex; justify-content: center; align-items: center;
               height: 100vh; margin: 0; }}
        .container {{ text-align: center; max-width: 600px; padding: 2rem; }}
        h1 {{ color: #e94560; }}
        a {{ color: #4ade80; }}
        code {{ background: #16213e; padding: 0.5rem 1rem; border-radius: 4px; display: block; margin: 1rem 0; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>GuatX-Code API</h1>
        <p>Le frontend n'est pas compilé. Pour l'activer:</p>
        <code>cd frontend && npm install && npm run build</code>
        <p>Puis relancez le serveur.</p>
        <p>En attendant, vous pouvez accéder à:</p>
        <ul style="list-style: none; padding: 0;">
            <li><a href="/docs">Documentation API (Swagger)</a></li>
            <li><a href="/health">Health Check</a></li>
        </ul>
    </div>
</body>
</html>
""")


# Catch-all route for SPA - must be last
@app.get("/{path:path}")
async def serve_spa(path: str):
    """Serve frontend for all non-API routes (SPA routing)"""
    # Skip API routes
    if path.startswith("api/") or path.startswith("ws/") or path == "docs" or path == "openapi.json" or path == "health":
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Not found")

    # Serve static file if it exists
    if FRONTEND_DIR:
        file_path = FRONTEND_DIR / path
        if file_path.exists() and file_path.is_file():
            return FileResponse(file_path)

        # Otherwise serve index.html for SPA routing
        if (FRONTEND_DIR / "index.html").exists():
            return FileResponse(FRONTEND_DIR / "index.html")

    from fastapi import HTTPException
    raise HTTPException(status_code=404, detail="Not found")


def main():
    """Entry point for guatx-code-server command"""
    import argparse
    import subprocess
    import uvicorn

    parser = argparse.ArgumentParser(
        description="GuatX-Code WebUI Server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  guatx-code-server                    # Start on localhost:8000
  guatx-code-server -p 8083            # Start on port 8083
  guatx-code-server -H 0.0.0.0         # Listen on all interfaces
  guatx-code-server -p 8083 -H 0.0.0.0 # Both
"""
    )
    parser.add_argument(
        "-p", "--port",
        type=int,
        default=8000,
        help="Port to listen on (default: 8000)"
    )
    parser.add_argument(
        "-H", "--host",
        type=str,
        default="127.0.0.1",
        help="Host to bind to (default: 127.0.0.1). Use 0.0.0.0 to allow external connections"
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload for development"
    )
    parser.add_argument(
        "--build-frontend",
        action="store_true",
        help="Build frontend before starting (requires Node.js)"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"GuatX-Code Server {Config.VERSION}"
    )

    args = parser.parse_args()

    # Build frontend if requested
    if args.build_frontend:
        frontend_path = Path(__file__).parent.parent / "frontend"
        if frontend_path.exists():
            print("Building frontend...")
            try:
                subprocess.run(["npm", "install"], cwd=frontend_path, check=True)
                subprocess.run(["npm", "run", "build"], cwd=frontend_path, check=True)
                print("Frontend built successfully!")
            except subprocess.CalledProcessError as e:
                print(f"Failed to build frontend: {e}")
            except FileNotFoundError:
                print("Node.js not found. Install Node.js to build frontend.")

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║                      GuatX-Code Server                       ║
╠══════════════════════════════════════════════════════════════╣
║  WebUI:    http://{args.host}:{args.port:<5}                            ║
║  API docs: http://{args.host}:{args.port}/docs                      ║
║  Health:   http://{args.host}:{args.port}/health                    ║
╠══════════════════════════════════════════════════════════════╣
║  Login:    admin@guatx.local / changeme                      ║
╚══════════════════════════════════════════════════════════════╝
""")

    if not FRONTEND_DIR:
        print("⚠️  Frontend not built. Run: cd frontend && npm install && npm run build")
        print("   Or use: guatx-code-server --build-frontend\n")

    uvicorn.run(
        "backend.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload or Config.DEBUG
    )


if __name__ == "__main__":
    main()
