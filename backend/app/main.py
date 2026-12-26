from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import DataError
from starlette.routing import Route

from . import api, chat, db, mcp_server, users
from .errors import RuleError


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open_pool()
    db.init_db()
    # The MCP app is attached as a route, so its own startup code must be run from here.
    async with mcp_server.mcp.session_manager.run():
        yield
    db.close_pool()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.include_router(users.router)
app.include_router(api.router)
app.include_router(chat.router)
# A plain route, not a mount: a mount at "/mcp" would redirect requests to "/mcp/".
app.router.routes.append(Route("/mcp", mcp_server.http_app))
# Safe to open to every origin: we use bearer tokens, never cookies, so another site
# cannot act as a signed-in user. Browser-based MCP clients need it.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["Mcp-Session-Id", "WWW-Authenticate"])


@app.exception_handler(RuleError)
def rule_error(_: Request, error: RuleError) -> JSONResponse:
    return JSONResponse(error.body(), error.http_status)


@app.exception_handler(DataError)
def bad_data(_: Request, __: DataError) -> JSONResponse:
    """Text PostgreSQL cannot store, such as a null byte."""
    return JSONResponse({"code": "INVALID_INPUT", "message": "The request contains invalid characters."}, 422)


@app.get("/ping")
def ping() -> dict:
    """For uptime monitors. It avoids the database so that frequent pings let Neon's free tier sleep."""
    return {"status": "awake"}


@app.get("/health")
def health() -> dict:
    with db.tx() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


# The built web app. Mounted last, so that it only answers paths nothing above has claimed.
WEB_APP = Path(__file__).resolve().parents[1] / "static"
if WEB_APP.is_dir():
    app.mount("/", StaticFiles(directory=WEB_APP, html=True))
