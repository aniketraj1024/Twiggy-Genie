"""Database connection pool, schema creation and dataset seeding."""
import json
from contextlib import contextmanager
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
_pool: ConnectionPool | None = None


def open_pool() -> None:
    global _pool
    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set (see .env.example)")
    # check= replaces connections that the server closed while idle.
    _pool = ConnectionPool(
        config.DATABASE_URL, min_size=1, max_size=10, open=True,
        kwargs={"row_factory": dict_row}, check=ConnectionPool.check_connection,
    )


def close_pool() -> None:
    if _pool:
        _pool.close()


@contextmanager
def tx():
    """One transaction: commits if the block succeeds, rolls back on any exception."""
    with _pool.connection() as conn:
        yield conn


def init_db() -> None:
    """Create tables and load the dataset. The lock stops two instances racing at startup."""
    with tx() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(727274)")
        conn.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))
        if conn.execute("SELECT count(*) AS n FROM dishes").fetchone()["n"] == 0:
            _seed(conn)


def _seed(conn) -> None:
    restaurants = json.loads((DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))
    with conn.cursor() as cur:
        for city in sorted({r["city"] for r in restaurants}):
            here = [r for r in restaurants if r["city"] == city]
            cur.execute(
                "INSERT INTO cities VALUES (%s, %s, %s)",
                (city, sum(r["lat"] for r in here) / len(here), sum(r["lng"] for r in here) / len(here)),
            )
        cur.executemany(
            "INSERT INTO restaurants VALUES (%(id)s, %(name)s, %(city)s, %(cuisine)s, %(description)s,"
            " %(lat)s, %(lng)s, %(rating)s, %(open_hours)s, %(is_open)s, %(price_band)s)",
            restaurants,
        )
        cur.executemany(
            "INSERT INTO dishes VALUES (%(id)s, %(restaurant_id)s, %(name)s, %(veg_type)s, %(jain_friendly)s,"
            " %(spice_level)s, %(allergens)s, %(price)s, %(prep_minutes)s, %(rating)s)",
            dishes,
        )
