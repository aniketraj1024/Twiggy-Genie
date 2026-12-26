# Architecture

> Written as the project is built. Parts marked *planned* do not exist yet.

```mermaid
flowchart LR
  U[User] --> W["Genie web app (React) - planned"]
  W --> A["Genie agent - planned"]
  A -->|MCP + user token| M["/mcp server - planned"]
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
| `chat_messages` | Genie's conversation history (*planned use*) |

### Guarantees made by the database itself

- Two active carts for one user are impossible (partial unique index).
- A cart with dishes from two restaurants is impossible (`cart_items` has composite foreign keys to both the cart's and the dish's restaurant).
- One confirmation can create at most one order (`orders.confirmation_id` is unique).

## How the MCP tools use the database (*planned*)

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

## Trade-offs

- **Plain SQL instead of an ORM.** Locks, constraints and transactions are visible in the code. The cost is no migration tool: changing a live table needs a manual `ALTER`.
- **Opaque random tokens instead of JWTs.** They can be revoked at once by deleting a row. The cost is one database lookup per request.
- **Order timetable instead of a background job.** Status is worked out from stored times, so a restart loses nothing. The cost is that stages follow a schedule and cannot react to events.
- **Stated budgets must be passed in.** The server enforces a hard limit only when the client sends it; it cannot read a chat held in another assistant.
