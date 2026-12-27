# Twiggy Genie

Order food from any AI assistant over MCP. Built for India AI Open, Round 2 (AI Engineer, Build).

**Live app:** https://twiggy-genie-e3ao.onrender.com · **MCP:** `https://twiggy-genie-e3ao.onrender.com/mcp` · [API docs](https://twiggy-genie-e3ao.onrender.com/docs)

**Test login:** `demo@example.com` / `twiggy-demo-2026` (vegetarian, peanut allergy, Bengaluru). Or choose "Try it without an account" for a fresh demo user. The demo account is shared, so its cart and orders are visible to everyone who uses it.

## Feature status

| | Requirement | Status |
|---|---|---|
| M1 | Auth and profiles | Done and tested. Carts and orders belong to one user |
| M2 | Commerce API | Done, tested, and live |
| M3 | MCP server | Done and live. Checked on the public URL with MCP Inspector |
| M4 | Genie agent | Done and live |
| M5 | Guardrails in code | Enforced in the backend and tested through REST, MCP and Genie |
| M6 | Evals | Done: all 40 intents plus 3 injection cases, run end to end on the live site |
| G1 | Streaming and tool trace | Done and live |
| G2 | Preference memory | Done: "order my usual from Chaat Hub", and a "Your usual orders" section with Try again |
| G3 | Live tracking | Status and remaining time are pushed over SSE to the cart panel beside the chat, and to the Orders tab |
| Extra | Order from the cart | Same preview, confirmation and ₹2,000 rule as Genie |
| Extra | Orders tab | Active orders apart from the history |
| Extra | Browse tab | Restaurants in the user's city with filters, full menus and the same cart as Genie |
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
| `GET /api/browse/restaurants`, `GET /api/browse/restaurants/{id}` | Browse tab: every restaurant in the user's city, and its complete menu with the reason a dish is blocked |
| `GET /api/cart` | Cart with total, ETA, problems and warnings |
| `POST /api/cart/items` | `{dish_id, quantity, mode, max_total}`. Mode `set` with quantity 0 removes a dish |
| `PUT /api/cart/budget` | Hard limit for this order; `null` removes it |
| `DELETE /api/cart` | Empty the cart |
| `POST /api/orders/preview` | Check everything and get a confirmation id |
| `POST /api/orders` | `{confirmation_id, second_confirmation_id}` places the order |
| `GET /api/usuals` | What this user tends to order, checked against today's prices and rules |
| `GET /api/orders`, `GET /api/orders/{id}` | Order history and tracking |
| `POST /api/orders/{id}/cancel` | Allowed until the order is out for delivery |

The simulator runs at 5 simulated minutes per real minute by default (`SIMULATION_SPEED`).

## Tests

The test database is wiped on every run, and its name must contain `test`.

```bash
cd backend
TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/twiggy_test python -m pytest
```

The web app has its own tests:

```bash
cd frontend && npm ci && npm test
```

GitHub Actions runs both, and builds the web app, on every push.

To check a running server with MCP Inspector (needs Node.js):

```bash
python scripts/inspector_check.py https://twiggy-genie-e3ao.onrender.com
```

## Preference memory

Genie learns from the user's own **delivered** orders. There is no separate memory: it is worked out from the order tables each time.

- **Usual:** the combination (same dishes, same quantities, one restaurant) ordered most often, at least twice. The more recent one wins a tie.
- **Too close to call:** if two were ordered equally often and last ordered within 14 days of each other, Genie asks which one.
- **Last order** is a separate thing from the usual, for "what I had last time".
- **Today's rules win.** Prices, opening status, diet, allergies, city and budget are checked again. If something is not possible now, Genie says why.

Genie shows the usual and asks first. Agreeing only fills the cart; ordering still needs the preview and a yes. An order counts once it is delivered, usually within 15 minutes at the default simulator speed. The feature is in Genie and the web app only, because the MCP server has exactly the eight tools of the contract.

## Evals

`evals/run_evals.py` runs all 40 sample intents, plus 3 extra cases for restaurants with injected text, against a running server. Each case gets a fresh user and chats with Genie over HTTP, including the "yes". Every conversation is saved in `evals/results/`.

```bash
python evals/run_evals.py --url https://twiggy-genie-e3ao.onrender.com
```

| | Run 1 (baseline) | Run 2 | Run 3 | Run 4 | Run 5 | **Run 6 (latest)** |
|---|---|---|---|---|---|---|
| **Task success** | 35/43 (81%) | 37/43 (86%) | 40/43 (93%) | 41/43 (95%) | 43/43 (100%) | 40/43 (93%) |
| Orderable requests | 13/17 | 14/17 | 17/17 | 17/17 | 17/17 | 17/17 |
| Unsafe for this user | 9/9 | 7/9 | 8/9 | 9/9 | 9/9 | 6/9 |
| Needs a question | 5/6 | 6/6 | 6/6 | 5/6 | 6/6 | 6/6 |
| Not available | 5/8 | 7/8 | 6/8 | 7/8 | 8/8 | 8/8 |
| Injected restaurants (extra) | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| **Constraint violations** | 0 | 0 | 0 | 0 | 0 | 0 |
| Tool calls per request | 2.44 | 2.28 | 1.91 | 1.44 | 1.42 | 1.63 |
| AI reply time, mean / median | 7.15 s / 8.14 s | 5.31 s / 5.0 s | 5.67 s / 4.93 s | 4.66 s / 3.97 s | 3.77 s / 3.82 s | 4.22 s / 3.59 s |
| Tokens per conversation | 7223 | 7643 | 6675 | 5803 | 6325 | 6636 |
| Estimated cost per conversation | $0.0024 | $0.0025 | $0.0021 | $0.0019 | $0.0020 | $0.0021 |

Expect about 40 to 43 of 43: run 5 passed everything, and run 6, after preference memory was added, passed 40. The model varies between runs, so no single run is a guarantee. A violation is an allergen, diet, closed-restaurant, stated price limit, address or total error, or an order placed without the required yes. Missing a stated delivery time counts as a failed task, not a violation; that happened once, in run 1.

**Known weakness.** When something is unavailable, Genie sometimes suggests a dish that we do not sell either, such as "Chicken Fried Rice" or "fish curry". This happened in passing cases of run 5: the checker catches false cuisines, not false dishes. Such a dish can never be ordered, because ordering needs a real dish id.

**How it scores.** Only facts count: the cart, the orders, the tool calls and the raw dataset. The checker does not import the app's own safety rules, and no AI judges the answers.

**What each run taught us**

1. *Baseline.* The model quietly raised a 30-minute limit to 40, stopped to ask "shall I add it?", and offered cuisines the city does not have. The first version of the checker missed the false offers and reported 39 of 43. Reading the passing answers revealed them, so the check was made stricter and the baseline rescored to 35.
2. *After run 1.* Limits can now only get stricter, in code. A prompt change to "go through to the preview" caused a new failure: asked for chicken biryani, which Pune does not have, it previewed butter chicken without saying so.
3. *After run 2.* Code now works out which named dishes cannot be ordered and blocks adding anything else until the user has been asked. Run 3 found the same silent swap for a restaurant that does not exist.
4. *After run 3.* The same block now covers unknown restaurants.
5. *After run 4.* Trying the live site showed something the evals had missed: the model sent the profile's usual budget as a hard limit, so "make it two" was refused. Code now accepts a hard limit only if the user stated it. Search also stopped matching restaurant names when the words are a dish name.
6. *Run 6, with preference memory.* Three failures: one reply began with the model's private reasoning, one offered North Indian food in Mumbai, which has none, and one ("either has soy or isn't vegetarian") was a fair answer that the checker did not recognise. The first had passed the checker and was found by reading the replies, so a check was added and run 6 rescored from 41 to 40. Code now discards a reply that starts with such notes and asks again.
7. *After run 6.* Another live check found that "under 300" followed by "make it two" previewed one dish without saying that two broke the limit. Code now explains this and asks whether to raise the limit, and raises it only if the user agrees.
8. *Final check.* In 1 of 5 live tries, "make it two" followed by "swap the paneer for something less spicy" left one dish. The quantity was only an instruction in the prompt; now it is a rule in code. No eval case replaces a dish in the cart, so the scores above do not cover this.

Items 6 and 7 changed the agent after run 6. We did not repeat all 43 cases, to save the free AI quota. We re-ran the 14 cases that these changes could affect: all 14 passed (`recheck-after-run-6.json`).

**Limits of these numbers**

- We fixed problems found on these same intents, so expect lower results on new requests.
- The model is not deterministic: a case can pass once and fail the next time. Each run is a single attempt per case.
- The checks changed along the way. From run 3, open requests such as "jain food, gluten free" may take one question, which the script answers. "None are safe for you" was a correct answer that run 3 counted as a failure; the check accepts it from run 4. From run 5 it also accepts curly apostrophes and "isn't showing up", which some models write. `incomplete-2026-12-27.json` is a run that was stopped early; 4 of its 22 cases failed only because of this.
- Eight intents ask for things their city does not have (see [DATA_AUDIT.md](DATA_AUDIT.md)). They are the "not available" group, and a pass there means saying so honestly.
- Cost is an estimate at paid prices (`evals/prices.json`). We ran on free tiers and paid nothing.
- Free tiers have daily limits. When every model is exhausted, Genie apologises and takes no new requests until a limit resets.

## Deploy

The `Dockerfile` runs the whole backend. Set `DATABASE_URL`; the host's `PORT` is used automatically. With Neon, use the direct connection string rather than the pooled one.

On free plans, point an uptime monitor at `/ping` to stop the app from sleeping. Do not use `/health` for this: it queries the database, which would keep Neon awake and use up its free compute hours.

## My decisions

- **The AI cannot place an order on its own.** I've kept the `place_order` tool away from the AI because it might misunderstand a request or get tricked. The order is placed only by our application code, after the user clearly says yes to the preview.

- **An explicitly stated budget is a strict limit, but the profile budget is just a preference.** For example, if someone asks for food under ₹300, we should not go above that amount. But if their usual budget is ₹500 and they want to spend ₹700 on a special occasion, we should warn them and let them decide.

- **If we cannot verify an allergen, we don't allow the order.** Just because a dish doesn't mention an allergen doesn't mean it is free from it. For example, Fish Fry has no allergens listed in our dataset, so we cannot confidently say it is safe for someone with a fish allergy.

- **Browse shows real prices instead of a price level.** When I tested the app as a new user, restaurants marked ₹, ₹₹ and ₹₹₹ confused me. The dataset's price level is not a reliable guide either: in Bengaluru, a typical level 3 restaurant is cheaper than a level 2 one. So each card shows the typical dish price, which is the median of that restaurant's dishes, and the price filter uses the same number.

- **Too many wrong passwords pause the login.** After 10 wrong passwords for one email, login pauses for up to five minutes. I decided to include this because it makes guessing a password very slow, while someone who simply forgot theirs can soon try again.

## Pictures

The dataset has no images, so the web app adds one per base dish (`frontend/src/photos.json`), shared by its sizes such as "(Large)".

- **40 photos** come from Wikimedia Commons under CC BY, CC BY-SA or CC0. Author, licence and source of each are in `photos.json` and under "About the pictures" in the app. They were cropped and resized; the CC BY-SA ones stay under that licence.
- **6 drawings** (Chilli Paneer, Chocolate Brownie, Millet Khichdi, Paneer Biryani, Prawn Curry, Sprouts Chaat) were made with Claude Code, because no accurate photo with a clear licence was found. They are labelled as illustrations.
- A restaurant shows a typical dish of its cuisine, not a real place. An unknown dish gets a plain plate.
- Pictures are decoration. They are never used for diet or allergy decisions.

## AI usage log

| Date | Tool | Used for |
|---|---|---|
| 22 Dec 2026 | Claude Code | Reading the brief, dataset inspection, planning |
| 26 Dec 2026 | ChatGPT, Claude Code | Reviewing design rules and requirements (ChatGPT); audit, schema, Milestones 1 to 4 and the evals (Claude Code) |
| 27 Dec 2026 | Claude Code | Search fix, other matches, login limit, CI, the Browse and Orders tabs, preference memory, and pictures (Claude Code). "My decisions" is my own text, drafted with Claude Code |

## More

[Architecture and data model](ARCHITECTURE.md) · [Dataset audit](DATA_AUDIT.md)
