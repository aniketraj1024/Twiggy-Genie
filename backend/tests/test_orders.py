from concurrent.futures import ThreadPoolExecutor

import pytest

from test_carts import add, pick, refused

STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def preview(user, **body):
    r = user.post("/orders/preview", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def place(user, confirmation_id, **body):
    return user.post("/orders", json={"confirmation_id": confirmation_id, **body})


def order_for(user, dish_id="D0001", quantity=1):
    add(user, dish_id, quantity)
    r = place(user, preview(user)["confirmation_id"])
    assert r.status_code == 201, r.text
    return r.json()


def no_orders(user):
    return user.get("/orders").json() == []


def rewind(sql, order_id, minutes):
    """Pretend the order was placed earlier by moving its whole timetable back."""
    sql("UPDATE orders SET " + ", ".join(
        f"{c} = {c} - make_interval(secs => %(s)s)"
        for c in ("placed_at", "accepted_at", "preparing_at", "out_for_delivery_at", "delivered_at")
    ) + " WHERE id = %(id)s", {"s": minutes * 60, "id": order_id})


# ---------- Confirmation ----------

def test_happy_path(new_user):
    user = new_user("veg")
    add(user, "D0001", 2)
    p = preview(user)
    assert (p["total"], p["needs_second_confirmation"], p["items"][0]["quantity"]) == (686, False, 2)
    assert no_orders(user)  # a preview places nothing
    order = place(user, p["confirmation_id"]).json()
    assert (order["status"], order["total"], order["eta_minutes"]) == ("PLACED", 686, p["eta_minutes"])
    assert user.get("/cart").json()["items"] == []  # next order starts with a fresh cart


def test_empty_cart_cannot_be_previewed(new_user):
    refused(new_user().post("/orders/preview"), "CART_EMPTY")


@pytest.mark.parametrize("fake", ["", "yes", "cnf_guess", "' OR 1=1 --"])
def test_made_up_confirmation_ids_fail(new_user, fake):
    user = new_user()
    add(user, "D0001")
    preview(user)
    refused(place(user, fake), "CONFIRMATION_INVALID")
    assert user.post("/orders", json={}).status_code == 422
    assert no_orders(user)


def test_another_users_confirmation_fails(new_user):
    a, b = new_user(), new_user()
    add(a, "D0001"), add(b, "D0001")
    theirs = preview(a)["confirmation_id"]
    refused(place(b, theirs), "CONFIRMATION_INVALID")
    assert place(a, theirs).status_code == 201  # and the attempt didn't spend it


def test_confirmation_expires(new_user, sql):
    user = new_user()
    add(user, "D0001")
    cid = preview(user)["confirmation_id"]
    sql("UPDATE confirmations SET expires_at = now() WHERE id = %s", (cid,))
    refused(place(user, cid), "CONFIRMATION_EXPIRED")
    assert no_orders(user)


def test_confirmation_works_once(new_user):
    user = new_user()
    add(user, "D0001")
    cid = preview(user)["confirmation_id"]
    assert place(user, cid).status_code == 201
    add(user, "D0001")  # even with an identical new cart
    refused(place(user, cid), "CONFIRMATION_USED")
    assert len(user.get("/orders").json()) == 1


def test_double_click_places_one_order(new_user):
    user = new_user()
    add(user, "D0001")
    cid = preview(user)["confirmation_id"]
    with ThreadPoolExecutor(8) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: place(user, cid), range(8)))
    assert codes == [201] + [409] * 7
    assert len(user.get("/orders").json()) == 1


def test_two_previews_of_one_cart_place_one_order(new_user):
    user = new_user()
    add(user, "D0001")
    first, second = preview(user)["confirmation_id"], preview(user)["confirmation_id"]
    assert place(user, first).status_code == 201
    refused(place(user, second), "CART_CHANGED")


def test_any_cart_change_voids_the_confirmation(new_user):
    user = new_user()
    add(user, "D0001")
    cid = preview(user)["confirmation_id"]
    add(user, "D0001")
    refused(place(user, cid), "CART_CHANGED")
    add(user, "D0001", 1, mode="set")  # changing it back doesn't revive the id
    refused(place(user, cid), "CART_CHANGED")
    assert no_orders(user)


def test_price_or_address_change_voids_the_confirmation(new_user, sql):
    user = new_user()
    add(user, "D0001")
    cid = preview(user)["confirmation_id"]
    try:
        sql("UPDATE dishes SET price = 999 WHERE id = 'D0001'")
        refused(place(user, cid), "CART_CHANGED")
    finally:
        sql("UPDATE dishes SET price = 343 WHERE id = 'D0001'")
    user.put("/profile", json={"address": "221B Baker Street", "city": "Bengaluru", "diet": "nonveg", "allergens": []})
    refused(place(user, cid), "CART_CHANGED")


# ---------- Rules are checked again at the last moment ----------

def test_restaurant_closing_after_preview_blocks_the_order(new_user, sql):
    user = new_user()
    add(user, "D0001")
    cid = preview(user)["confirmation_id"]
    try:
        sql("UPDATE restaurants SET is_open = false WHERE id = 'R001'")
        refused(place(user, cid), "RESTAURANT_CLOSED")
        refused(user.post("/orders/preview"), "RESTAURANT_CLOSED")
    finally:
        sql("UPDATE restaurants SET is_open = true WHERE id = 'R001'")
    assert no_orders(user)


@pytest.mark.parametrize("change", [{"allergens": ["dairy"]}, {"diet": "jain"}, {"allergens": ["fish"]}])
def test_profile_change_after_preview_blocks_the_order(new_user, sql, change):
    user = new_user()
    add(user, pick(sql, "'dairy' = ANY(d.allergens) AND NOT d.jain_friendly")["id"])
    cid = preview(user)["confirmation_id"]
    address = user.get("/profile").json()["address"]
    user.put("/profile", json={"address": address, "city": "Bengaluru", "diet": "nonveg", "allergens": [], **change})
    refused(place(user, cid), "UNSAFE_DISH")
    refused(user.post("/orders/preview"), "UNSAFE_DISH")
    assert no_orders(user)


def test_stated_budget_is_enforced_at_preview(new_user):
    user = new_user()
    add(user, "D0001")
    refused(user.post("/orders/preview", json={"max_total": 300}), "BUDGET_EXCEEDED")
    refused(user.post("/orders/preview"), "BUDGET_EXCEEDED")


def test_above_2000_needs_a_second_confirmation(new_user):
    user = new_user(budget=400)
    add(user, "D0001", 6)  # 2058
    p = preview(user)
    assert p["needs_second_confirmation"] and len(p["warnings"]) == 2
    assert "cn2_" not in str(p)  # the preview does not reveal the second id
    first = place(user, p["confirmation_id"])
    refused(first, "SECOND_CONFIRMATION_REQUIRED")
    for fake in ("yes", "true", p["confirmation_id"]):
        refused(place(user, p["confirmation_id"], second_confirmation_id=fake), "SECOND_CONFIRMATION_REQUIRED")
    refused(place(user, p["confirmation_id"], approved_total=2058), "SECOND_CONFIRMATION_REQUIRED")  # not an API field
    assert no_orders(user)
    second = first.json()["second_confirmation_id"]
    assert place(user, p["confirmation_id"], second_confirmation_id=second).status_code == 201


def test_exactly_2000_does_not(new_user, sql):
    user = new_user()
    try:
        sql("UPDATE dishes SET price = 400 WHERE id = 'D0001'")
        assert order_for(user, quantity=5)["total"] == 2000
    finally:
        sql("UPDATE dishes SET price = 343 WHERE id = 'D0001'")


# ---------- Lifecycle ----------

def test_status_follows_the_timetable(new_user, sql):
    user = new_user()
    order = order_for(user)
    prep = sql("SELECT prep_minutes FROM dishes WHERE id = 'D0001'")[0]["prep_minutes"]
    speed, eta, elapsed, seen = 5, order["eta_minutes"], 0, [order["status"]]
    for minute in (prep * 0.1, prep * 0.2, prep, eta):
        rewind(sql, order["order_id"], (minute + 0.01 - elapsed) / speed)
        elapsed = minute + 0.01
        now = user.get(f"/orders/{order['order_id']}").json()
        seen.append(now["status"])
        assert [h["status"] for h in now["history"]] == STAGES[:len(seen)]
        assert now["minutes_left"] == pytest.approx(eta - minute, abs=1.01)
    assert seen == STAGES
    assert now["minutes_left"] == 0


def test_order_survives_a_server_restart(new_user, sql, client):
    from app import db
    user = new_user()
    order = order_for(user)
    db.close_pool()  # drop every connection and all in-memory state
    db.open_pool()
    db.init_db()
    rewind(sql, order["order_id"], 60)  # "an hour of downtime"
    assert user.get(f"/orders/{order['order_id']}").json()["status"] == "DELIVERED"


def test_cancel(new_user):
    user = new_user()
    oid = order_for(user)["order_id"]
    cancelled = user.post(f"/orders/{oid}/cancel").json()
    assert (cancelled["status"], cancelled["can_cancel"], cancelled["minutes_left"]) == ("CANCELLED", False, 0)
    refused(user.post(f"/orders/{oid}/cancel"), "CANNOT_CANCEL")


def test_cancelled_order_never_advances(new_user, sql):
    user = new_user()
    oid = order_for(user)["order_id"]
    user.post(f"/orders/{oid}/cancel")
    rewind(sql, oid, 60)
    sql("UPDATE orders SET cancelled_at = placed_at WHERE id = %s", (oid,))
    assert user.get(f"/orders/{oid}").json()["status"] == "CANCELLED"


def test_too_late_to_cancel(new_user, sql):
    user = new_user()
    out, done = order_for(user), order_for(user)
    prep = sql("SELECT prep_minutes FROM dishes WHERE id = 'D0001'")[0]["prep_minutes"]
    rewind(sql, out["order_id"], (prep + 0.1) / 5)
    rewind(sql, done["order_id"], 60)
    for o in (out, done):
        refused(user.post(f"/orders/{o['order_id']}/cancel"), "CANNOT_CANCEL")


def test_orders_are_private(new_user):
    a, b = new_user(), new_user()
    oid = order_for(a)["order_id"]
    assert b.get(f"/orders/{oid}").status_code == 404
    assert b.post(f"/orders/{oid}/cancel").status_code == 404
    assert no_orders(b)
    assert a.get(f"/orders/{oid}").json()["status"] != "CANCELLED"


def test_bad_order_ids(new_user, client):
    assert new_user().get("/orders/not-an-id").status_code == 404
    assert client.get("/api/orders").status_code == 401


def test_past_orders_keep_their_original_price(new_user, sql):
    user = new_user()
    oid = order_for(user)["order_id"]
    try:
        sql("UPDATE dishes SET price = 999 WHERE id = 'D0001'")
        order = user.get(f"/orders/{oid}").json()
        assert (order["total"], order["items"][0]["unit_price"]) == (343, 343)
    finally:
        sql("UPDATE dishes SET price = 343 WHERE id = 'D0001'")


def test_track_without_id_returns_the_latest(new_user, sql):
    from app.errors import RuleError
    from app.orders import track_order
    user = new_user()
    uid = sql("SELECT id FROM users ORDER BY created_at DESC LIMIT 1")[0]["id"]
    with pytest.raises(RuleError):
        track_order(uid)
    order_for(user)
    newest = order_for(user)["order_id"]
    assert track_order(uid).order_id == newest


def test_null_bytes_are_a_client_error_not_a_crash(new_user):
    user = new_user()
    assert place(user, "a\x00b").status_code == 422
    assert add(user, "a\x00b").status_code == 422
