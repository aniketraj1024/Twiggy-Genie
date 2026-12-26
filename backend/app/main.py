from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import db, users


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open_pool()
    db.init_db()
    yield
    db.close_pool()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.include_router(users.router)


@app.get("/health")
def health() -> dict:
    with db.tx() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}
