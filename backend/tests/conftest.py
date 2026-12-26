"""Tests run against a real PostgreSQL database, because constraints and transactions matter here.

Set TEST_DATABASE_URL to an EMPTY, disposable database: its tables are dropped first.
"""
import os

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import config

TEST_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@localhost:5433/twiggy_test")


@pytest.fixture(scope="session")
def client():
    if "test" not in psycopg.conninfo.conninfo_to_dict(TEST_URL)["dbname"]:
        pytest.exit("TEST_DATABASE_URL must name a database containing 'test': it gets wiped")
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    config.DATABASE_URL = TEST_URL
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def sql(client):
    from app.db import tx

    def run(query, params=()):
        with tx() as conn:
            cur = conn.execute(query, params)
            return cur.fetchall() if cur.description else None

    return run


class Api:
    """A signed-in user for tests."""

    def __init__(self, client, token):
        self.client, self.headers = client, {"Authorization": f"Bearer {token}"}

    def __getattr__(self, method):
        return lambda path, **kw: getattr(self.client, method)("/api" + path, headers=self.headers, **kw)


@pytest.fixture
def new_user(client):
    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=None):
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        return Api(client, client.post("/api/eval/token", json=body).json()["token"])

    return make
