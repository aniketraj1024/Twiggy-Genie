import psycopg
import pytest

PERSON = {"email": "Asha@example.com", "password": "correct horse", "address": "12 MG Road", "city": "Bengaluru",
          "diet": "veg", "allergens": ["Peanuts"], "default_budget": 400}
EVAL = {"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_dataset_is_seeded(sql):
    assert sql("SELECT count(*) AS n FROM restaurants")[0]["n"] == 120
    assert sql("SELECT count(*) AS n FROM dishes")[0]["n"] == 3000


def test_seeding_twice_changes_nothing(sql):
    from app.db import init_db
    init_db()
    assert sql("SELECT count(*) AS n FROM dishes")[0]["n"] == 3000


def test_signup_login_logout(client, sql):
    r = client.post("/api/auth/signup", json=PERSON)
    assert r.status_code == 201
    assert r.json()["profile"]["allergens"] == ["peanut"]
    assert "password" not in r.text
    assert sql("SELECT password_hash FROM users WHERE email = 'asha@example.com'")[0]["password_hash"].startswith("$argon2id$")

    assert client.post("/api/auth/signup", json=PERSON).status_code == 409
    assert client.post("/api/auth/login", json={"email": PERSON["email"], "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x"}).status_code == 401

    token = client.post("/api/auth/login", json={"email": PERSON["email"], "password": PERSON["password"]}).json()["token"]
    assert client.get("/api/profile", headers=auth(token)).status_code == 200
    assert client.post("/api/auth/logout", headers=auth(token)).status_code == 204
    assert client.get("/api/profile", headers=auth(token)).status_code == 401


def test_eval_token_contract(client, sql):
    first, second = (client.post("/api/eval/token", json=EVAL) for _ in range(2))
    assert first.status_code == 200
    assert list(first.json()) == ["token"]
    assert first.json()["token"] != second.json()["token"]
    profile = client.get("/api/profile", headers=auth(first.json()["token"])).json()
    assert (profile["diet"], profile["allergens"], profile["city"], profile["default_budget"]) == ("veg", ["peanut"], "Bengaluru", 500)
    assert profile["location_source"] == "city_reference"


def test_eval_users_get_the_average_restaurant_location(client, sql):
    client.post("/api/eval/token", json={"diet": "jain", "city": "Pune"})
    user = sql("SELECT lat, lng FROM users ORDER BY created_at DESC LIMIT 1")[0]
    avg = sql("SELECT avg(lat) AS lat, avg(lng) AS lng FROM restaurants WHERE city = 'Pune'")[0]
    assert user["lat"] == pytest.approx(avg["lat"]) and user["lng"] == pytest.approx(avg["lng"])


@pytest.mark.parametrize("change", [{"diet": "carnivore"}, {"city": "Paris"}, {"budget": -5}])
def test_eval_token_rejects_bad_profiles(client, change):
    assert client.post("/api/eval/token", json={**EVAL, **change}).status_code == 422


@pytest.mark.parametrize("headers", [{}, auth("garbage"), {"Authorization": "Basic abc"}])
def test_bad_credentials_are_rejected(client, headers):
    assert client.get("/api/profile", headers=headers).status_code == 401


def test_expired_token_is_rejected(client, sql):
    token = client.post("/api/eval/token", json=EVAL).json()["token"]
    sql("UPDATE auth_tokens SET expires_at = now() - interval '1 second'")
    assert client.get("/api/profile", headers=auth(token)).status_code == 401


def test_raw_tokens_are_not_stored(client, sql):
    token = client.post("/api/eval/token", json=EVAL).json()["token"]
    assert sql("SELECT 1 FROM auth_tokens WHERE token_hash = %s", (token,)) == []


def test_users_only_change_their_own_profile(client):
    a, b = (client.post("/api/eval/token", json=EVAL).json()["token"] for _ in range(2))
    body = {"address": "New place", "city": "Pune", "diet": "jain", "allergens": ["fish"]}
    changed = client.put("/api/profile", headers=auth(a), json=body).json()
    assert (changed["diet"], changed["unverifiable_allergens"]) == ("jain", ["fish"])
    assert client.get("/api/profile", headers=auth(b)).json()["diet"] == "veg"


def test_location_must_be_in_the_city(client):
    base = {**PERSON, "email": "far@example.com"}
    assert client.post("/api/auth/signup", json={**base, "lat": 28.6, "lng": 77.2}).status_code == 422
    assert client.post("/api/auth/signup", json={**base, "lat": 12.9}).status_code == 422
    ok = client.post("/api/auth/signup", json={**base, "lat": 12.95, "lng": 77.6})
    assert ok.json()["profile"]["location_source"] == "user"


def test_database_itself_blocks_mixed_restaurant_carts(client, sql):
    client.post("/api/eval/token", json=EVAL)
    uid = sql("SELECT id FROM users ORDER BY created_at DESC LIMIT 1")[0]["id"]
    cart = sql("INSERT INTO carts (user_id, restaurant_id) VALUES (%s, 'R001') RETURNING id", (uid,))[0]["id"]
    add = "INSERT INTO cart_items VALUES (%s, %s, %s, 1)"
    sql(add, (cart, "D0001", "R001"))
    for restaurant in ("R001", "R002"):  # D0026 belongs to R002
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            sql(add, (cart, "D0026", restaurant))
    with pytest.raises(psycopg.errors.UniqueViolation):
        sql("INSERT INTO carts (user_id) VALUES (%s)", (uid,))


def test_password_guessing_is_slowed_down(client, monkeypatch):
    from app import users
    person = {**PERSON, "email": "guess@example.com"}
    client.post("/api/auth/signup", json=person)
    attempt = lambda password, email="Guess@example.com": client.post("/api/auth/login", json={"email": email, "password": password}).status_code
    assert [attempt("wrong") for _ in range(9)] == [401] * 9
    assert attempt(person["password"]) == 200  # a success clears the count
    assert [attempt("wrong") for _ in range(11)] == [401] * 10 + [429]
    assert attempt(person["password"]) == 429  # even the right one has to wait
    assert attempt("wrong", "someone-else@example.com") == 401  # other accounts are unaffected
    monkeypatch.setattr(users, "WRONG_PASSWORD_WINDOW", 0)
    assert attempt(person["password"]) == 200  # after the wait


def test_extra_tokens_can_be_created_and_revoked(client):
    mine, stranger = (client.post("/api/eval/token", json=EVAL).json()["token"] for _ in range(2))
    extra = client.post("/api/auth/tokens", headers=auth(mine)).json()["token"]
    assert extra != mine and client.get("/api/profile", headers=auth(extra)).status_code == 200
    assert client.delete("/api/auth/tokens", headers=auth(mine)).json() == {"revoked": 1}
    status = {t: client.get("/api/profile", headers=auth(t)).status_code for t in (mine, extra, stranger)}
    assert status == {mine: 200, extra: 401, stranger: 200}
    assert client.post("/api/auth/tokens").status_code == 401


def test_ping_does_not_touch_the_database(client, monkeypatch):
    from app import db

    def no_database():
        raise AssertionError("ping used the database")

    monkeypatch.setattr(db, "tx", no_database)
    assert client.get("/ping").json() == {"status": "awake"}
    with pytest.raises(AssertionError):
        client.get("/health")  # proves the trap works
