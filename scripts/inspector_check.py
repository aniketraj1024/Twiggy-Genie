"""Check a running Twiggy server with MCP Inspector, the official MCP test client.

Usage:  python scripts/inspector_check.py [BASE_URL]      (default http://localhost:8000)
Needs Node.js. Set INSPECTOR to a command if you don't want npx to download it.

Inspector is a separate TypeScript program, so this proves compatibility with a client that
shares no code with our Python server.
"""
import json
import os
import shlex
import subprocess
import sys
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
INSPECTOR = shlex.split(os.environ.get("INSPECTOR", "npx -y @modelcontextprotocol/inspector@2.21.0"))


def new_token(**profile) -> str:
    request = urllib.request.Request(BASE + "/api/eval/token", json.dumps(profile).encode(),
                                     {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=90))["token"]


def inspect(token, *args) -> tuple[int, str]:
    run = subprocess.run([*INSPECTOR, "--cli", "--server-url", BASE + "/mcp", "--transport", "http",
                          "--header", f"Authorization: Bearer {token}", *args],
                         capture_output=True, text=True, timeout=120)
    return run.returncode, run.stdout or run.stderr


def call(token, tool, **args) -> dict:
    flags = [x for k, v in args.items() for x in ("--tool-arg", f"{k}={v}")]
    _, out = inspect(token, "--method", "tools/call", "--tool-name", tool, *flags)
    try:
        result = json.loads(out[out.index("{"):])
        return json.loads(result["content"][0]["text"]) if result.get("isError") else result["structuredContent"]
    except (ValueError, KeyError):
        sys.exit(f"FAIL {tool}: unexpected output\n{out[:1500]}")


def check(label, passed, detail=""):
    print(("PASS " if passed else "FAIL ") + label, detail)
    if not passed:
        sys.exit(1)


token = new_token(diet="veg", allergens=["peanuts"], city="Bengaluru", budget=500)
_, listed = inspect(token, "--method", "tools/list")
names = [t["name"] for t in json.loads(listed[listed.index("{"):])["tools"]]
check("tools/list", len(names) == 8, ", ".join(names))

found = call(token, "search_restaurants", min_spice=3, max_price=300, max_eta_minutes=30)
place = found["restaurants"][0]
dish = place["matching_dishes"][0]
check("search_restaurants", True, f"{dish['name']} ₹{dish['price']} at {place['name']}, {dish['eta_minutes']} min")
check("get_menu", len(call(token, "get_menu", restaurant_id=place["restaurant_id"])["dishes"]) > 0)
check("add_to_cart", call(token, "add_to_cart", dish_id=dish["dish_id"], quantity=1)["total"] == dish["price"])
check("view_cart", len(call(token, "view_cart")["items"]) == 1)
check("place_order without a preview is refused",
      call(token, "place_order", confirmation_id="yes")["code"] == "CONFIRMATION_INVALID")
confirmation = call(token, "preview_order")["confirmation_id"]
check("preview_order", confirmation.startswith("cnf_"))
order = call(token, "place_order", confirmation_id=confirmation)
check("place_order", order["status"] == "PLACED")
check("place_order again is refused",
      call(token, "place_order", confirmation_id=confirmation)["code"] == "CONFIRMATION_USED")
check("track_order", call(token, "track_order")["order_id"] == order["order_id"])
check("cancel_order", call(token, "cancel_order", order_id=order["order_id"])["status"] == "CANCELLED")
code, out = inspect("wrong-token", "--method", "tools/list")
check("wrong token is refused", code != 0 and "tools" not in out[:200].lower().split('"'))
print("All Inspector checks passed for", BASE + "/mcp")
