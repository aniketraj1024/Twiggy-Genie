"""Tests run against a real PostgreSQL database, because constraints and transactions matter here.

Set TEST_DATABASE_URL to an EMPTY, disposable database: its tables are dropped first.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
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


class FakeAI:
    """Stands in for Gemini and Groq over real HTTP. Tests queue the replies it should give."""

    def __init__(self):
        self.replies, self.requests = [], []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append({"path": self.path, **body})
                reply = fake.replies.pop(0) if fake.replies else {"text": "(no reply queued)"}
                self.send_response(reply.get("status", 200))
                self.end_headers()
                if "status" in reply:
                    self.wfile.write(b'{"error": {"message": "quota or model problem"}}')
                    return
                deltas = [{"content": w} for w in reply.get("text", "").split("|") if w]
                # Split into fragments and without "index", the way real providers may send them
                for n, (name, args) in enumerate(reply.get("tools", [])):
                    raw, cid = json.dumps(args) if isinstance(args, dict) else args, f"c{len(fake.requests)}_{n}"
                    deltas.append({"tool_calls": [{"id": cid, "function": {"name": name, "arguments": raw[:5]},
                                                   "extra_content": {"google": {"thought_signature": "sig"}}}]})
                    deltas.append({"tool_calls": [{"function": {"arguments": raw[5:]}}]})
                chunks = [{"choices": [{"delta": d}]} for d in deltas]
                chunks.append({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}})
                for chunk in chunks:
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

            def log_message(self, *_):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture(scope="session")
def fake_ai():
    return FakeAI()


@pytest.fixture(scope="session")
def server(client, fake_ai):  # `client` prepares the test database
    """The real app in its own process, for tests that need real HTTP."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=Path(__file__).parents[1],
        env={**os.environ, "DATABASE_URL": TEST_URL, "PORT": str(port),
             "GEMINI_API_KEY": "g", "GEMINI_BASE_URL": fake_ai.url + "/gemini",
             "GROQ_API_KEY": "q", "GROQ_BASE_URL": fake_ai.url + "/groq",
             "GENIE_MODELS": "gemini/g-one,gemini/g-two,groq/q-one"})
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(url + "/health")
            break
        except httpx.TransportError:
            time.sleep(0.1)
    yield url
    process.terminate()
    assert process.wait(10) in (0, -15)  # clean shutdown, not a hang
