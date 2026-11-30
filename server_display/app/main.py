"""FastAPI application entry point."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.config import get_settings
from app.visitor import visitor_middleware

# Rate limiter instance
limiter = Limiter(key_func=get_remote_address)


from app.mcp_server import create_mcp

# Application MCP courante, recreee a chaque demarrage (voir create_mcp).
_mcp_state: dict = {}


async def _mcp_delegate(scope, receive, send):
    await _mcp_state["app"](scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    settings = get_settings()
    print(f"Server starting on {settings.host}:{settings.port}")
    print(f"DB: {settings.db_path}")
    print(f"SDS root: {settings.sds_root}")
    if settings.editing_enabled:
        print(f"Edit mode: ENABLED (backup dir: {settings.backup_dir})")
    else:
        print("Edit mode: DISABLED (use --edit-password to enable)")

    # Initialize metrics database
    from app.routes.metrics import init_metrics
    await init_metrics()

    # streamable_http_app() doit etre appele AVANT d'acceder a mcp.session_manager.
    mcp = create_mcp()
    _mcp_state["app"] = mcp.streamable_http_app()
    async with mcp.session_manager.run():
        yield

    print("Server shutting down")


app = FastAPI(
    title="Inventory Server",
    description="Chemical inventory API with FTS5 search, SDS management, and ICPE reporting",
    version="2.0.0",
    lifespan=lifespan,
)

# Register rate limiter
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add security headers to all responses."""
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    # Pages HTML : revalidees a chaque chargement (ETag -> 304, quasi gratuit). Les JS/CSS
    # sont versionnes par ?v=N dans le HTML, donc ne se perimeront jamais si le HTML est a jour.
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.middleware("http")(visitor_middleware)


def setup_routes():
    """Import and include all routers."""
    from app.routes import search, suggest, inventory, icpe, stock, metrics, files, export, labels

    app.include_router(search.router, prefix="/api", tags=["search"])
    app.include_router(suggest.router, prefix="/api", tags=["search"])
    app.include_router(inventory.router, prefix="/api", tags=["inventory"])
    app.include_router(icpe.router, prefix="/api", tags=["icpe"])
    app.include_router(stock.router, prefix="/api", tags=["stock"])
    app.include_router(metrics.router, prefix="/api/metrics", tags=["metrics"])
    app.include_router(files.router, tags=["files"])
    app.include_router(export.router, prefix="/api", tags=["export"])
    app.include_router(labels.router, prefix="/api", tags=["print"])


def setup_mcp():
    """Monte /mcp AVANT le StaticFiles de '/', sinon il serait masque."""
    app.mount("/mcp", _mcp_delegate)


def setup_static_files():
    """Mount static files directory."""
    static_dir = Path(__file__).parent.parent / "static"
    if static_dir.exists():
        # Mount at root with html=True to serve index.html for /
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")


# Setup routes and static files on import
setup_routes()
setup_mcp()
setup_static_files()
