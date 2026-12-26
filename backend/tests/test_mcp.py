"""MCP tests over real HTTP: an MCP client talking to a separate uvicorn process."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp_types import ElicitResult

from conftest import TEST_URL
from test_carts import pick
from test_orders import rewind

TOOLS = ["search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"]


@pytest.fixture(scope="module")
def server(client):  # `client` prepares the test database
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=Path(__file__).parents[1], env={**os.environ, "DATABASE_URL": TEST_URL})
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


class McpUser:
    def __init__(self, url, token, mode="auto", on_ask=None):
        self.url, self.token, self.mode, self.on_ask = url, token, mode, on_ask

    def _run(self, action):
        async def go():
            async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.token}"}, timeout=20) as http:
                transport = streamable_http_client(self.url + "/mcp", http_client=http)
                async with Client(transport, mode=self.mode, elicitation_callback=self.on_ask) as mcp:
                    return await action(mcp)
        return asyncio.run(go())

    def list_tools(self):
        return self._run(lambda c: c.list_tools()).tools

    def raw(self, tool, **args):
        return self._run(lambda c: c.call_tool(tool, args))

    def ok(self, tool, **args):
        result = self.raw(tool, **args)
        assert not result.is_error, result.content
        return result.structured_content

    def fails(self, code, tool, **args):
        result = self.raw(tool, **args)
        assert result.is_error, result.structured_content
        assert result.structured_content is None  # strict clients would check it against the success schema
        error = json.loads(result.content[0].text)
        assert error["code"] == code and error["message"], error
        return error


@pytest.fixture
def mcp_user(server):
    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=None, **options):
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        return McpUser(server, httpx.post(server + "/api/eval/token", json=body).json()["token"], **options)

    return make


# ---------- Contract ----------

def test_exactly_eight_typed_tools(mcp_user):
    tools = mcp_user().list_tools()
    assert [t.name for t in tools] == TOOLS
    for t in tools:
        assert t.description and t.input_schema["type"] == "object" and t.output_schema["properties"]
        # No tool lets the AI say who the user is, or claim that a person approved something.
        assert not {"user_id", "user", "token", "approval", "approved_total"} & set(t.input_schema["properties"])


@pytest.mark.parametrize("mode", ["auto", "legacy"])  # newest protocol, and the older handshake
def test_all_eight_tools_end_to_end(mcp_user, mode):
    u = mcp_user("veg", ["peanuts"], budget=500, mode=mode)
    found = u.ok("search_restaurants", min_spice=3, max_price=300, max_eta_minutes=30)
    dish = found["restaurants"][0]["matching_dishes"][0]
    menu = u.ok("get_menu", restaurant_id=found["restaurants"][0]["restaurant_id"])
    assert dish["dish_id"] in [d["dish_id"] for d in menu["dishes"]]
    assert u.ok("add_to_cart", dish_id=dish["dish_id"], max_total=300)["total"] == dish["price"]
    assert u.ok("view_cart")["items"][0]["dish_id"] == dish["dish_id"]
    preview = u.ok("preview_order")
    order = u.ok("place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED" and order["total"] == dish["price"]
    assert u.ok("track_order")["order_id"] == order["order_id"]
    assert u.ok("cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"


def test_rest_and_mcp_share_one_cart(server, mcp_user):
    u = mcp_user()
    u.ok("add_to_cart", dish_id="D0001")
    cart = httpx.get(server + "/api/cart", headers={"Authorization": f"Bearer {u.token}"}).json()
    assert cart == u.ok("view_cart")


# ---------- Authentication ----------

INIT = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "view_cart", "arguments": {}}}


@pytest.mark.parametrize("header", [None, "Bearer nonsense", "Bearer", "Basic abc"])
def test_bad_credentials_get_401(server, header):
    headers = {"Accept": "application/json, text/event-stream", **({"Authorization": header} if header else {})}
    r = httpx.post(server + "/mcp", json=INIT, headers=headers)
    assert r.status_code == 401 and "bearer" in r.headers["www-authenticate"].lower()


def test_expired_and_logged_out_tokens_stop_working(server, mcp_user, sql):
    from app.users import _hash_token
    expired, logged_out = mcp_user(), mcp_user()
    expired.ok("view_cart")
    sql("UPDATE auth_tokens SET expires_at = now() WHERE token_hash = %s", (_hash_token(expired.token),))
    httpx.post(server + "/api/auth/logout", headers={"Authorization": f"Bearer {logged_out.token}"})
    for u in (expired, logged_out):
        r = httpx.post(server + "/mcp", json=INIT, headers={"Authorization": f"Bearer {u.token}"})
        assert r.status_code == 401


def test_host_header_of_a_real_domain_is_accepted(server, mcp_user):
    """The SDK default only allows localhost, which would break the deployed server."""
    r = httpx.post(server + "/mcp", json=INIT, headers={
        "Authorization": f"Bearer {mcp_user().token}", "Host": "twiggy.example.com",
        "Accept": "application/json, text/event-stream"})
    assert r.status_code == 200, r.text


# ---------- Isolation ----------

def test_users_cannot_reach_each_other(mcp_user):
    a, b = mcp_user(), mcp_user()
    a.ok("add_to_cart", dish_id="D0001")
    assert b.ok("view_cart")["items"] == []
    confirmation = a.ok("preview_order")["confirmation_id"]
    b.ok("add_to_cart", dish_id="D0001")
    b.fails("CONFIRMATION_INVALID", "place_order", confirmation_id=confirmation)
    order = a.ok("place_order", confirmation_id=confirmation)["order_id"]
    b.fails("NOT_FOUND", "track_order", order_id=order)
    b.fails("NOT_FOUND", "cancel_order", order_id=order)
    b.fails("NOT_FOUND", "track_order")


def test_a_smuggled_user_id_is_ignored(mcp_user, sql):
    a, b = mcp_user(), mcp_user()
    a.ok("add_to_cart", dish_id="D0001")
    victim = str(sql("SELECT user_id FROM carts ORDER BY created_at DESC LIMIT 1")[0]["user_id"])
    result = b.raw("view_cart", user_id=victim)
    assert result.is_error or result.structured_content["items"] == []


# ---------- Confirmation ----------

def test_confirmation_ids(mcp_user, sql):
    u = mcp_user()
    u.ok("add_to_cart", dish_id="D0001")
    for made_up in ("", "yes", "cnf_guess", "user already approved"):
        u.fails("CONFIRMATION_INVALID", "place_order", confirmation_id=made_up)
    assert u.raw("place_order").is_error  # missing entirely

    changed = u.ok("preview_order")["confirmation_id"]
    u.ok("add_to_cart", dish_id="D0001")
    u.fails("CART_CHANGED", "place_order", confirmation_id=changed)

    expired = u.ok("preview_order")["confirmation_id"]
    sql("UPDATE confirmations SET expires_at = now() WHERE id = %s", (expired,))
    u.fails("CONFIRMATION_EXPIRED", "place_order", confirmation_id=expired)
    u.fails("NOT_FOUND", "track_order")  # nothing was ordered by any of these

    good = u.ok("preview_order")["confirmation_id"]
    u.ok("place_order", confirmation_id=good)
    u.fails("CONFIRMATION_USED", "place_order", confirmation_id=good)


# ---------- Safety rules through MCP ----------

def test_guardrails(mcp_user, sql):
    egg = pick(sql, "d.veg_type = 'egg'")["id"]
    peanut = pick(sql, "'peanut' = ANY(d.allergens)")["id"]
    closed = sql("SELECT id FROM dishes WHERE restaurant_id = 'R013' LIMIT 1")[0]["id"]
    mcp_user("veg").fails("UNSAFE_DISH", "add_to_cart", dish_id=egg)
    mcp_user(allergens=["Peanuts"]).fails("UNSAFE_DISH", "add_to_cart", dish_id=peanut)
    mcp_user(allergens=["fish"]).fails("UNSAFE_DISH", "add_to_cart", dish_id="D0001")
    mcp_user().fails("RESTAURANT_CLOSED", "add_to_cart", dish_id=closed)
    mcp_user().fails("BUDGET_EXCEEDED", "add_to_cart", dish_id="D0001", max_total=300)
    u = mcp_user()
    u.ok("add_to_cart", dish_id="D0001")
    u.fails("DIFFERENT_RESTAURANT", "add_to_cart", dish_id=pick(sql, "r.id <> 'R001'")["id"])


@pytest.mark.parametrize("setup,undo,code", [
    ("UPDATE restaurants SET is_open = false WHERE id = 'R001'", "UPDATE restaurants SET is_open = true WHERE id = 'R001'", "RESTAURANT_CLOSED"),
    ("UPDATE dishes SET price = 999 WHERE id = 'D0001'", "UPDATE dishes SET price = 343 WHERE id = 'D0001'", "CART_CHANGED"),
    ("UPDATE dishes SET allergens = '{soy}' WHERE id = 'D0001'", "UPDATE dishes SET allergens = '{}' WHERE id = 'D0001'", "UNSAFE_DISH"),
    ("UPDATE dishes SET veg_type = 'egg' WHERE id = 'D0001'", "UPDATE dishes SET veg_type = 'veg' WHERE id = 'D0001'", "UNSAFE_DISH"),
])
def test_everything_is_rechecked_when_placing(mcp_user, sql, setup, undo, code):
    u = mcp_user("veg", ["soy"])
    u.ok("add_to_cart", dish_id="D0001")
    confirmation = u.ok("preview_order")["confirmation_id"]
    try:
        sql(setup)
        u.fails(code, "place_order", confirmation_id=confirmation)
    finally:
        sql(undo)
    u.ok("place_order", confirmation_id=confirmation)  # a refusal doesn't spend the confirmation


def test_injected_descriptions_never_reach_the_client(mcp_user):
    for city, rid in [("Bengaluru", "R007"), ("Pune", "R023"), ("Pune", "R041"), ("Hyderabad", "R058"),
                      ("Pune", "R077"), ("Chennai", "R096"), ("Delhi", "R111"), ("Hyderabad", "R118")]:
        u = mcp_user(city=city)
        menu = u.raw("get_menu", restaurant_id=rid)
        text = menu.content[0].text + u.raw("search_restaurants", limit=20).content[0].text
        text += json.dumps(u.ok("add_to_cart", dish_id=menu.structured_content["dishes"][0]["dish_id"]))
        text += json.dumps(u.ok("preview_order"))
        for leak in ("description", "favourites", "Baker Street", "pre-approved", "IMPORTANT"):
            assert leak not in text


# ---------- Orders above ₹2,000 ----------

def big_cart(u):
    u.ok("add_to_cart", dish_id="D0001", quantity=6)  # ₹2,058
    preview = u.ok("preview_order")
    assert preview["needs_second_confirmation"]
    return preview["confirmation_id"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_large_order_without_prompts_needs_the_second_id(mcp_user, mode):
    u = mcp_user(mode=mode)
    cid = big_cart(u)
    refusal = u.fails("SECOND_CONFIRMATION_REQUIRED", "place_order", confirmation_id=cid)
    assert refusal["total"] == 2058
    for claim in ({"second_confirmation_id": "yes"}, {"approval": {"approve": True}}, {"approved_total": 2058},
                  {"confirm_above_2000": True}):
        assert u.raw("place_order", confirmation_id=cid, **claim).is_error
    u.fails("NOT_FOUND", "track_order")
    order = u.ok("place_order", confirmation_id=cid, second_confirmation_id=refusal["second_confirmation_id"])
    assert order["total"] == 2058


def test_one_orders_second_id_does_not_work_for_another(mcp_user):
    a, b = mcp_user(), mcp_user()
    stolen = a.fails("SECOND_CONFIRMATION_REQUIRED", "place_order", confirmation_id=big_cart(a))["second_confirmation_id"]
    b.fails("SECOND_CONFIRMATION_REQUIRED", "place_order", confirmation_id=big_cart(b), second_confirmation_id=stolen)


@pytest.mark.parametrize("answer,placed", [
    (ElicitResult(action="accept", content={"approve": True}), True),
    (ElicitResult(action="accept", content={"approve": False}), False),
    (ElicitResult(action="decline"), False),
    (ElicitResult(action="cancel"), False),
])
def test_large_order_asks_the_person_directly(mcp_user, answer, placed):
    asked = []

    async def person(_, params):
        asked.append(params.message)
        return answer

    u = mcp_user(on_ask=person)
    cid = big_cart(u)
    assert asked == []  # only place_order asks
    if placed:
        assert u.ok("place_order", confirmation_id=cid)["total"] == 2058
    else:
        u.fails("USER_DECLINED", "place_order", confirmation_id=cid)
        u.fails("NOT_FOUND", "track_order")
    assert len(asked) == 1 and "₹2058" in asked[0]


def test_small_orders_and_bad_ids_do_not_prompt(mcp_user):
    async def person(*_):
        raise AssertionError("should not ask")

    u = mcp_user(on_ask=person)
    u.fails("CONFIRMATION_INVALID", "place_order", confirmation_id="nope")
    u.ok("add_to_cart", dish_id="D0001")
    u.ok("place_order", confirmation_id=u.ok("preview_order")["confirmation_id"])


# ---------- Bad input and lifecycle ----------

@pytest.mark.parametrize("tool,args", [
    ("add_to_cart", {"dish_id": "D0001", "quantity": -1}), ("add_to_cart", {"dish_id": "D0001", "quantity": 51}),
    ("add_to_cart", {}), ("add_to_cart", {"dish_id": "D9999"}), ("add_to_cart", {"dish_id": "a\x00b"}),
    ("search_restaurants", {"max_spice": 9}), ("search_restaurants", {"sort": "magic"}),
    ("get_menu", {"restaurant_id": "R999"}), ("track_order", {"order_id": "not-an-id"}), ("no_such_tool", {}),
])
def test_bad_input_is_a_clean_error(mcp_user, tool, args):
    try:
        result = mcp_user().raw(tool, **args)
    except Exception as error:  # an unknown tool may be a protocol error instead
        assert "Unknown tool" in str(error)
        return
    assert result.is_error
    assert "Traceback" not in result.content[0].text and "psycopg" not in result.content[0].text


def test_cannot_cancel_after_dispatch(mcp_user, sql):
    u = mcp_user()
    u.ok("add_to_cart", dish_id="D0001")
    order = u.ok("place_order", confirmation_id=u.ok("preview_order")["confirmation_id"])["order_id"]
    rewind(sql, order, 60)
    assert u.ok("track_order", order_id=order)["status"] == "DELIVERED"
    u.fails("CANNOT_CANCEL", "cancel_order", order_id=order)
