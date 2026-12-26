# Twiggy Genie

Order food from any AI assistant over MCP. Built for India AI Open, Round 2 (AI Engineer, Build).

**Live app:** https://twiggy-genie-e3ao.onrender.com (choose "Try it without an account", or sign up) · ([API docs](https://twiggy-genie-e3ao.onrender.com/docs)) · **MCP:** `https://twiggy-genie-e3ao.onrender.com/mcp`

**Status: in progress.** See the checklist below; an item is ticked only when it is implemented and tested.

| | Requirement | Status |
|---|---|---|
| M1 | Auth and profiles | Done and tested. Carts and orders belong to one user |
| M2 | Commerce API | Done, tested, and live |
| M3 | MCP server | Done and live. Checked on the public URL with MCP Inspector |
| M4 | Genie agent | Done and live |
| M5 | Guardrails in code | Enforced in the backend and tested through REST, MCP and Genie |
| M6 | Evals | Intents audited; no eval script yet |
| G1 | Streaming and tool trace | Done and live |
| G2 | Preference memory | Partly: Genie sees the last five orders, so "my usual" has context |
| G3 | Live tracking | Status changes are pushed over SSE to the orders panel beside the chat |
| Bonus | Hinglish, voice | Hinglish works live. Voice uses the browser's speech features and is tested only with a simulated microphone |

## Setup

Needs Python 3.11+ and PostgreSQL 13+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
export DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/twiggy
cd backend && uvicorn app.main:app --port 8000
```

The first start creates the tables and loads the dataset. API docs are at `http://localhost:8000/docs`.

To run Genie, also set `GEMINI_API_KEY` or `GROQ_API_KEY`. Build the web app once, and the server will serve it at `/`:

```bash
cd frontend && npm ci && npm run build
```

## Get a test token

```bash
curl -X POST https://twiggy-genie-e3ao.onrender.com/api/eval/token \
  -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

Each call creates a fresh user. Send the token as `Authorization: Bearer <token>`, to both the REST API and the MCP server. It is valid for 7 days.

## Connect over MCP

- **URL:** `https://twiggy-genie-e3ao.onrender.com/mcp` (locally `http://localhost:8000/mcp`)
- **Transport:** Streamable HTTP
- **Auth:** header `Authorization: Bearer <token>`

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

**MCP Inspector** (tested):

```bash
npx @modelcontextprotocol/inspector@2.21.0 --cli --server-url https://twiggy-genie-e3ao.onrender.com/mcp --transport http --header "Authorization: Bearer <token>" --method tools/list
```

**Cursor** (`mcp.json`; not tested yet):

```json
{"mcpServers": {"twiggy": {"url": "https://twiggy-genie-e3ao.onrender.com/mcp", "headers": {"Authorization": "Bearer <token>"}}}}
```

**Claude Code** (not tested yet):

```bash
claude mcp add --transport http twiggy https://twiggy-genie-e3ao.onrender.com/mcp --header "Authorization: Bearer <token>"
```

Failed calls return `isError: true` with JSON text such as `{"code": "UNSAFE_DISH", "message": "..."}`.

**Orders above ₹2,000.** If the client supports MCP elicitation, the server asks the person directly. Otherwise the first `place_order` is refused with a `second_confirmation_id`, to be sent back after the user confirms again. See [ARCHITECTURE.md](ARCHITECTURE.md#orders-above-2000) for what this does and does not prove.

## REST API

All of these need the bearer token. Errors look like `{"code": "UNSAFE_DISH", "message": "..."}`.

| Endpoint | Purpose |
|---|---|
| `GET /api/restaurants` | Search. Filters: `query`, `cuisine`, `diet`, `exclude_allergens`, `max_price`, `min_rating`, `max_eta_minutes`, `min_spice`, `max_spice`, `sort`, `limit` |
| `GET /api/restaurants/{id}/menu` | Menu, limited to dishes the user can eat |
| `GET /api/cart` | Cart with total, ETA, problems and warnings |
| `POST /api/cart/items` | `{dish_id, quantity, mode, max_total}`. Mode `set` with quantity 0 removes a dish |
| `PUT /api/cart/budget` | Hard limit for this order; `null` removes it |
| `DELETE /api/cart` | Empty the cart |
| `POST /api/orders/preview` | Check everything and get a confirmation id |
| `POST /api/orders` | `{confirmation_id, second_confirmation_id}` places the order |
| `GET /api/orders`, `GET /api/orders/{id}` | Order history and tracking |
| `POST /api/orders/{id}/cancel` | Allowed until the order is out for delivery |

The simulator runs at 5 simulated minutes per real minute by default (`SIMULATION_SPEED`).

## Tests

The test database is wiped on every run, and its name must contain `test`.

```bash
cd backend
TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/twiggy_test python -m pytest
```

To check a running server with MCP Inspector (needs Node.js):

```bash
python scripts/inspector_check.py https://twiggy-genie-e3ao.onrender.com
```

## Deploy

The `Dockerfile` runs the whole backend. Set `DATABASE_URL`; the host's `PORT` is used automatically. With Neon, use the direct connection string rather than the pooled one.

On free plans, point an uptime monitor at `/ping` to stop the app from sleeping. Do not use `/health` for this: it queries the database, which would keep Neon awake and use up its free compute hours.

## AI usage log

| Date | Tool | Used for |
|---|---|---|
| 22 Dec 2026 | Claude Code | Reading the brief, dataset inspection, planning |
| 26 Dec 2026 | ChatGPT, Claude Code | Reviewing design rules and requirements (ChatGPT); audit, schema, Milestones 1 to 4 code and tests (Claude Code) |

## More

[Architecture and data model](ARCHITECTURE.md) · [Dataset audit](DATA_AUDIT.md)
