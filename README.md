# Twiggy Genie

Order food from any AI assistant over MCP. Built for India AI Open, Round 2 (AI Engineer, Build).

**Status: in progress.** See the checklist below; an item is ticked only when it is implemented and tested.

| | Requirement | Status |
|---|---|---|
| M1 | Auth and profiles | Done and tested. Carts and orders belong to one user |
| M2 | Commerce API | Done and tested locally. Not deployed yet |
| M3 | MCP server | Not started |
| M4 | Genie agent | Not started |
| M5 | Guardrails in code | Diet, allergens, budget, ₹2,000 and injection rules enforced in the backend and tested. MCP and agent checks follow with M3 and M4 |
| M6 | Evals | Intents audited; no eval script yet |

## Setup

Needs Python 3.11+ and PostgreSQL 13+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
export DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/twiggy
cd backend && uvicorn app.main:app --port 8000
```

The first start creates the tables and loads the dataset. API docs are at `http://localhost:8000/docs`.

## Get a test token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

Each call creates a fresh user. Send the token as `Authorization: Bearer <token>`.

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
| `POST /api/orders` | `{confirmation_id, confirm_above_2000}` places the order |
| `GET /api/orders`, `GET /api/orders/{id}` | Order history and tracking |
| `POST /api/orders/{id}/cancel` | Allowed until the order is out for delivery |

The simulator runs at 5 simulated minutes per real minute by default (`SIMULATION_SPEED`).

## Tests

The test database is wiped on every run, and its name must contain `test`.

```bash
cd backend
TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/twiggy_test python -m pytest
```

## AI usage log

| Date | Tool | Used for |
|---|---|---|
| 22 Dec 2026 | Claude Code | Reading the brief, dataset inspection, planning |
| 26 Dec 2026 | ChatGPT, Claude Code | Reviewing the design rules (ChatGPT); audit, schema, Milestones 1 and 2 code and tests (Claude Code) |

## More

[Architecture and data model](ARCHITECTURE.md) · [Dataset audit](DATA_AUDIT.md)
