-- Twiggy Genie schema (PostgreSQL 13+). Safe to run repeatedly.

-- ---------- Catalogue (seeded from data/, read-only at runtime) ----------

CREATE TABLE IF NOT EXISTS cities (
    name    text PRIMARY KEY,
    -- Average of the city's restaurant coordinates. A deterministic reference
    -- point for users without coordinates, NOT the real city centre.
    ref_lat double precision NOT NULL,
    ref_lng double precision NOT NULL
);

CREATE TABLE IF NOT EXISTS restaurants (
    id          text PRIMARY KEY,              -- R001..R120, kept from the dataset
    name        text NOT NULL,
    city        text NOT NULL REFERENCES cities(name),
    cuisine     text NOT NULL,
    description text NOT NULL,                 -- UNTRUSTED (prompt injections). Never return it.
    lat         double precision NOT NULL,
    lng         double precision NOT NULL,
    rating      numeric(2,1) NOT NULL,
    open_hours  text NOT NULL,                 -- informational only
    is_open     boolean NOT NULL,              -- decides whether orders are accepted
    price_band  int NOT NULL CHECK (price_band BETWEEN 1 AND 4)
);
CREATE INDEX IF NOT EXISTS restaurants_city_idx ON restaurants (city, cuisine);

CREATE TABLE IF NOT EXISTS dishes (
    id            text PRIMARY KEY,            -- D0001..D3000
    restaurant_id text NOT NULL REFERENCES restaurants(id),
    name          text NOT NULL,
    veg_type      text NOT NULL CHECK (veg_type IN ('veg', 'egg', 'nonveg')),
    jain_friendly boolean NOT NULL,
    spice_level   int NOT NULL CHECK (spice_level BETWEEN 0 AND 5),  -- README says 1-5, data has 0
    allergens     text[] NOT NULL CHECK (
        allergens <@ ARRAY['dairy','egg','gluten','peanut','shellfish','soy','tree_nut']),
    price         int NOT NULL CHECK (price > 0),                    -- whole rupees
    prep_minutes  int NOT NULL CHECK (prep_minutes > 0),
    rating        numeric(2,1) NOT NULL,
    UNIQUE (id, restaurant_id)                 -- target of cart_items' composite key
);
CREATE INDEX IF NOT EXISTS dishes_restaurant_idx ON dishes (restaurant_id);

-- ---------- Users ----------

CREATE TABLE IF NOT EXISTS users (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email           text UNIQUE,               -- stored lowercase; NULL for evaluation users
    password_hash   text,                      -- argon2; NULL for evaluation users
    diet            text NOT NULL CHECK (diet IN ('veg', 'jain', 'eggetarian', 'nonveg')),
    allergens       text[] NOT NULL DEFAULT '{}',  -- may hold unknown ones (e.g. fish): they block ordering
    default_budget  int CHECK (default_budget > 0),    -- a preference: warns, never blocks
    address         text NOT NULL,
    city            text NOT NULL REFERENCES cities(name),
    lat             double precision NOT NULL,
    lng             double precision NOT NULL,
    location_source text NOT NULL CHECK (location_source IN ('user', 'city_reference')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK ((email IS NULL) = (password_hash IS NULL))
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash text PRIMARY KEY,               -- SHA-256; the real token is never stored
    user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);

-- ---------- Cart ----------

CREATE TABLE IF NOT EXISTS carts (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id text REFERENCES restaurants(id),   -- NULL while empty
    status        text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'ordered')),
    max_total     int CHECK (max_total > 0),   -- budget the user stated for this order: HARD limit
    version       int NOT NULL DEFAULT 1,      -- +1 on every change, which voids old confirmations
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, restaurant_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_cart_per_user ON carts (user_id) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS cart_items (
    cart_id       uuid NOT NULL,
    dish_id       text NOT NULL,
    restaurant_id text NOT NULL,
    quantity      int NOT NULL CHECK (quantity BETWEEN 1 AND 50),
    PRIMARY KEY (cart_id, dish_id),
    -- Together these two keys make a mixed-restaurant cart impossible in the database itself.
    FOREIGN KEY (cart_id, restaurant_id) REFERENCES carts (id, restaurant_id) ON DELETE CASCADE,
    FOREIGN KEY (dish_id, restaurant_id) REFERENCES dishes (id, restaurant_id)
);

-- ---------- Confirmation and orders ----------

CREATE TABLE IF NOT EXISTS confirmations (
    id               text PRIMARY KEY,         -- random, unguessable
    user_id          uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    cart_id          uuid NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
    cart_fingerprint text NOT NULL,            -- hash of cart version, dishes, quantities, prices, address
    total            int NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    expires_at       timestamptz NOT NULL,
    used_at          timestamptz,              -- set once, in the same transaction as the order
    second_id        text                      -- only for totals above Rs 2,000; revealed when place_order first refuses
);
ALTER TABLE confirmations ADD COLUMN IF NOT EXISTS second_id text;  -- for databases created before this column

CREATE TABLE IF NOT EXISTS orders (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id       text NOT NULL REFERENCES restaurants(id),
    confirmation_id     text NOT NULL UNIQUE REFERENCES confirmations(id),  -- one order per confirmation
    total               int NOT NULL,
    address             text NOT NULL,         -- copy, so later profile edits don't rewrite history
    eta_minutes         int NOT NULL,
    -- The simulator: the whole timetable is written when the order is placed, and the
    -- status is whichever stage's time has passed. Nothing runs in memory.
    placed_at           timestamptz NOT NULL,
    accepted_at         timestamptz NOT NULL,
    preparing_at        timestamptz NOT NULL,
    out_for_delivery_at timestamptz NOT NULL,
    delivered_at        timestamptz NOT NULL,
    cancelled_at        timestamptz,
    CHECK (placed_at <= accepted_at AND accepted_at <= preparing_at
           AND preparing_at <= out_for_delivery_at AND out_for_delivery_at <= delivered_at)
);
CREATE INDEX IF NOT EXISTS orders_user_idx ON orders (user_id, placed_at DESC);

CREATE TABLE IF NOT EXISTS order_items (
    order_id   uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    dish_id    text NOT NULL REFERENCES dishes(id),
    name       text NOT NULL,                  -- name and price copied at order time
    unit_price int NOT NULL,
    quantity   int NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, dish_id)
);

-- ---------- Genie chat (used from Milestone 4) ----------

CREATE TABLE IF NOT EXISTS chat_messages (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id uuid NOT NULL,
    message    jsonb NOT NULL,                 -- one LLM message: user, assistant or tool result
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_session_idx ON chat_messages (user_id, session_id, id);
