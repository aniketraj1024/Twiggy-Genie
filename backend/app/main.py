from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg import DataError

from . import api, db, users
from .errors import RuleError


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open_pool()
    db.init_db()
    yield
    db.close_pool()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.include_router(users.router)
app.include_router(api.router)


@app.exception_handler(RuleError)
def rule_error(_: Request, error: RuleError) -> JSONResponse:
    return JSONResponse({"code": error.code, "message": error.message}, error.http_status)


@app.exception_handler(DataError)
def bad_data(_: Request, __: DataError) -> JSONResponse:
    """Text PostgreSQL cannot store, such as a null byte."""
    return JSONResponse({"code": "INVALID_INPUT", "message": "The request contains invalid characters."}, 422)


@app.get("/health")
def health() -> dict:
    with db.tx() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}
