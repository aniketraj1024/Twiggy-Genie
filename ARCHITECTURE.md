# Architecture

```mermaid
flowchart LR
  U[User] --> W["Genie web app (React)"]
  W --> A["Genie agent"]
  A -->|MCP + user token| M["/mcp server"]
  X["Claude Desktop, Inspector, evaluators"] -->|MCP + user token| M
  W -->|REST| R[Commerce API]
  M --> S["Shared business rules"]
  R --> S
  S --> D[(PostgreSQL)]
```

Everything runs in one FastAPI process. The REST API and the MCP tools call the same Python functions, so there is one copy of every rule. The complete schema is `backend/app/schema.sql`.

## Data model

```mermaid
erDiagram
  cities ||--o{ restaurants : has
  cities ||--o{ users : "live in"
  restaurants ||--o{ dishes : serves
  users ||--o{ auth_tokens : "logs in with"
  users ||--o{ carts : owns
  restaurants |o--o{ carts : "chosen for"
  carts ||--o{ cart_items : contains
  dishes ||--o{ cart_items : "added as"
  users ||--o{ confirmations : receives
  carts ||--o{ confirmations : "previewed as"
  confirmations ||--o| orders : "used once for"
  users ||--o{ orders : places
  restaurants ||--o{ orders : prepares
  orders ||--o{ order_items : contains
  dishes ||--o{ order_items : "copied from"
  users ||--o{ chat_messages : writes

  users {
    uuid id PK
    text email UK
    text diet
    text_array allergens
    int default_budget "warns only"
    text location_source
  }
  carts {
    uuid id PK
    uuid user_id FK
    text restaurant_id FK
    text status "one active per user"
    int max_total "hard limit"
    int version "plus 1 on every change"
  }
  cart_items {
    uuid cart_id PK
    text dish_id PK
    text restaurant_id FK
    int quantity
  }
  confirmations {
    text id PK
    uuid user_id FK
    uuid cart_id FK
    text cart_fingerprint
    int total
    timestamptz expires_at
    timestamptz used_at
  }
  orders {
    uuid id PK
    text confirmation_id UK
    int total
    timestamptz placed_at
    timestamptz delivered_at
    timestamptz cancelled_at
  }
```

| Table | Purpose |
|---|---|
| `cities` | Reference point per city, for users without coordinates |
| `restaurants`, `dishes` | The dataset, ids unchanged |
| `users` | Login plus profile. Evaluation users have no email or password |
| `auth_tokens` | SHA-256 of each bearer token, with an expiry |
| `carts` | One active cart per user; finished carts stay as history |
| `cart_items` | Dishes and quantities |
| `confirmations` | What `preview_order` promised: whose cart, exactly what, how much, until when |
| `orders`, `order_items` | Permanent record, with names and prices copied at order time |
| `chat_messages` | Genie's conversation history |

### Guarantees made by the database itself

- Two active carts for one user are impossible (partial unique index).
- A cart with dishes from two restaurants is impossible (`cart_items` has composite foreign keys to both the cart's and the dish's restaurant).
- One confirmation can create at most one order (`orders.confirmation_id` is unique).

## How the MCP tools use the database

| Tool | Reads | Writes |
|---|---|---|
| `search_restaurants` | restaurants, dishes, user | - |
| `get_menu` | restaurants, dishes, user | - |
| `add_to_cart` | dishes, restaurants, user | carts (version + 1), cart_items. Quantity 0 removes |
| `view_cart` | carts, cart_items, dishes | - |
| `preview_order` | the cart, rechecking every rule | carts.max_total, confirmations |
| `place_order` | confirmations and cart, both locked, rechecking every rule | orders, order_items, confirmations.used_at, carts.status |
| `track_order` | orders | - |
| `cancel_order` | orders, locked | orders.cancelled_at |

Every query filters by the user id that came from the bearer token. No tool accepts a user id.

## Backend modules

| File | Job |
|---|---|
| `rules.py` | Pure diet, allergen and ETA functions |
| `catalog.py` | Search and menus |
| `preferences.py` | Usual and last orders, worked out from the order history |
| `carts.py` | The cart, and `build_cart`, which re-runs every rule |
| `orders.py` | Preview, place, track, cancel, simulator |
| `api.py` | Thin REST routes over those services |
| `mcp_server.py` | The eight MCP tools over the same services |
| `genie.py`, `chat.py`, `llm.py` | The agent, its streaming endpoint, and the AI model client |
| `schemas.py` | Typed outputs; an allowlist without restaurant descriptions |

## Why an unsafe order cannot be placed

1. `add_to_cart` refuses a dish that breaks the diet or an allergy, or comes from a closed, out-of-city or different restaurant.
2. `preview_order` re-runs every rule and stores a fingerprint of the cart version, dishes, quantities, prices and address.
3. `place_order` locks the confirmation and the cart, compares the fingerprint, re-runs every rule, then saves the order and spends the confirmation in one transaction.

A stated budget is saved in its own transaction, so a refused attempt cannot be bypassed by retrying without it.

## MCP request lifecycle

1. The client sends `POST /mcp` with a bearer token and a tool name with arguments.
2. The SDK's auth check calls `user_for_token()`, the same function as the REST API. No valid token means `401`, and no tool code runs.
3. The SDK validates the arguments against the tool's input schema.
4. The tool takes the user id from the verified token. No tool has a user id argument.
5. The tool calls `catalog`, `carts` or `orders`, which apply the rules in a database transaction.
6. The result is a typed model from `schemas.py`, sent as structured content. A broken rule becomes `isError: true` with a code and a message.

The MCP app is a route in the FastAPI app, so it shares the connection pool. FastAPI's lifespan opens the pool, prepares the database, and starts the MCP session manager, then stops them in reverse order.

## Orders above ₹2,000

An AI can set any boolean argument, so a flag proves nothing. `place_order` therefore needs one of these:

1. **The person's own answer.** If the client supports elicitation (protocol 2026-07-28), the server sends the question to the client, which shows it to the person. The answer comes back through the protocol, not as a tool argument.
2. **A second id.** Otherwise the first attempt is always refused, and only that refusal reveals `second_confirmation_id`. It cannot be guessed, skipped, or used for another order.

**What this does not prove.** In case 2, an AI that ignores its instructions could send the second id back without asking. In case 1 we trust the client to show the question to a person. No server can verify what happens inside someone else's assistant. Genie, our own client, only sends the second id after another message from the person.

## Preference memory

`preferences.py` answers "what does this user usually order?" from `orders` and `order_items`. Nothing extra is stored, so there is nothing to keep in sync.

**Retrieval.** One query, filtered by the user id from the token, reads orders that were delivered and not cancelled.

**Ranking, per restaurant**

1. Group orders by their exact dishes and quantities.
2. Sort by number of orders, then by the most recent date.
3. The top one is a *usual* if it was ordered at least twice (`MIN_TIMES`).
4. Another with the same count is a usual too, if both were last ordered within 14 days of each other (`CLOSE_DAYS`). Genie then asks. If they are further apart, the recent one wins: tastes change.
5. The most recent order is marked separately, because "last time" and "usual" can differ.

Example: A ordered 3 times, last in November; B ordered once, yesterday. The usual is A and the last order is B.

**Why history cannot override safety.** A past order is turned into a list of dish ids and quantities, then passed to `build_cart()`, the same check that the cart, preview and order use. So prices, diet, allergies, opening status, city and budget are always today's. Adding it goes through the normal cart, which checks once more.

**Ask first.** When a message is about earlier orders, code refuses `add_to_cart` until Genie has shown the usual and the user has replied.

**Limits.** Different quantities count as different combinations. A usual needs exact repeats, so `favourite_dishes` also lists single dishes ordered at least twice. A dish cannot vanish from the menu, because the database refuses to delete one that was ordered; the code still handles that case.

## Browse tab

Browse is a second way to fill the same cart. It has no ordering rules of its own:

- Two read-only endpoints list the restaurants in the user's city and their full menus. The city comes from the profile, never from the request.
- `rules.dish_problems()` marks blocked dishes. It is the same function that `add_to_cart` uses, and a test checks that they agree on every dish.
- A card's ETA is the fastest dish that this user may order.
- The Add buttons call the existing cart endpoint. A change made in Browse cancels any preview that Genie showed earlier.

## Genie

Genie is an MCP client of our own `/mcp` endpoint, over HTTP and with the user's own token. For each message it gives the AI model the profile, the cart, the last five orders and seven tools, then loops: the model asks for a tool, Genie calls it, the model sees the result.

**The confirmation gate is code.** The model is not given `place_order`. Genie calls it only if both are true:

1. The last thing shown was an order preview. This is stored with that message, so any other reply cancels it.
2. The user's next message is a clear yes. `is_yes()` accepts only messages made entirely of yes-words, so "yes but make it two" goes to the model instead.

Previews and confirmations are written by code from tool results, so their numbers cannot be made up, and "yes" needs no AI call.

**Ask or act.** The prompt says to act when the message names anything searchable (dish, cuisine, taste, budget), and to ask one question when it does not, or when it refers to an empty cart. This part is the model's judgement, so the evals measure it.

**Model fallback.** Models are tried in order. One that is overloaded, silent for 15 seconds or out of quota is skipped for a while.

## Order lifecycle

Stage times are fixed when the order is placed: accepted at 10% of prep time, preparing at 20%, out for delivery when the slowest dish is ready, delivered at the promised ETA. All are divided by `SIMULATION_SPEED`. Status is whichever stage the database clock has passed. Orders can be cancelled until they are out for delivery.

## Trade-offs

- **Search filters in Python.** One city has at most 500 dishes, so loading them and using the same rule function as the cart is simple and safe. A larger catalogue would need filtering in SQL.
- **Stateless MCP.** No sessions are kept in memory, so a restart disconnects nobody. The cost is that clients on the older protocol cannot receive the large-order prompt and use the second id instead.
- **Bearer tokens instead of OAuth.** The contest contract needs a plain token. Clients that only support OAuth sign-in cannot connect.

- **Plain SQL instead of an ORM.** Locks, constraints and transactions are visible in the code. The cost is no migration tool: changing a live table needs a manual `ALTER`.
- **Opaque random tokens instead of JWTs.** They can be revoked at once by deleting a row. The cost is one database lookup per request.
- **Order timetable instead of a background job.** Status is worked out from stored times, so a restart loses nothing. The cost is that stages follow a schedule and cannot react to events.
- **A swap keeps its quantity.** When a dish is replaced, code carries its quantity over unless the user gave another one. The replacement goes through the normal cart checks. If it is refused, the cart is put back as it was and Genie asks.
- **Limits belong to the user.** Genie drops a hard limit that the user never stated, and never raises one itself. If a change breaks the limit, code asks one yes-or-no question and raises it only to the amount named. A limit ends with its order.
- **Stated budgets must be passed in.** The server enforces a hard limit only when the client sends it; it cannot read a chat held in another assistant.
