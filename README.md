# Twiggy Genie

Order food from any AI assistant over MCP. Built for India AI Open, Round 2 (AI Engineer, Build).

**Status: in progress.** See the checklist below; an item is ticked only when it is implemented and tested.

| | Requirement | Status |
|---|---|---|
| M1 | Auth and profiles | Done for sign-up, login, profile and eval token. Per-user carts and orders follow in M2 |
| M2 | Commerce API | Not started (tables exist) |
| M3 | MCP server | Not started |
| M4 | Genie agent | Not started |
| M5 | Guardrails in code | Diet and allergen rules written and unit-tested; not yet enforced on carts or orders |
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
| 26 Dec 2026 | ChatGPT, Claude Code | Reviewing the design rules (ChatGPT); audit, schema, Milestone 1 code and tests (Claude Code) |

## More

[Architecture and data model](ARCHITECTURE.md) · [Dataset audit](DATA_AUDIT.md)
