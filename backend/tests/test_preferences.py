"""Preference memory. D0001 and other R001 dishes are used because R001 is open and in Bengaluru."""
from datetime import datetime, timedelta, timezone

import pytest

from app.preferences import _as_of_now, meal_of, rank
from test_carts import add, pick
from test_orders import place, preview, rewind

DAY = 24 * 60
NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


def dish(sql, name, restaurant="R001"):
    return sql("SELECT * FROM dishes WHERE restaurant_id = %s AND name LIKE %s ORDER BY id LIMIT 1", (restaurant, name))[0]


def delivered(user, sql, items, days_ago=1):
    """A real order through the real API, then moved into the past."""
    for dish_id, quantity in items.items():
        r = add(user, dish_id, quantity, mode="set")
        assert r.status_code == 200, r.text
    r = place(user, preview(user)["confirmation_id"])
    assert r.status_code == 201, r.text
    rewind(sql, r.json()["order_id"], days_ago * DAY)
    return r.json()["order_id"]


def usuals(user):
    return user.get("/usuals").json()


def combos(user):
    return [({i["dish_id"]: i["quantity"] for i in c["items"]}, c["times_ordered"], c["is_usual"], c["is_last_order"])
            for c in usuals(user)[0]["combinations"]]


def history(*orders):
    """(items, days ago) pairs for the pure ranking function, newest first."""
    return [{"items": items, "placed_at": NOW - timedelta(days=days)} for items, days in sorted(orders, key=lambda o: o[1])]


# ---------- Ranking (no database) ----------

def test_frequency_beats_recency():
    ranked = rank(history(({"A": 1}, 1), ({"B": 2}, 5), ({"B": 2}, 40)))
    assert [(c["items"], c["is_usual"], c["is_last_order"]) for c in ranked] == [({"B": 2}, True, False), ({"A": 1}, False, True)]


def test_quantity_is_part_of_the_combination():
    assert [c["times"] for c in rank(history(({"A": 1}, 1), ({"A": 2}, 2)))] == [1, 1]


def test_a_tie_asks_only_if_both_are_recent():
    close = rank(history(({"A": 1}, 1), ({"A": 1}, 9), ({"B": 1}, 5), ({"B": 1}, 7)))
    assert [c["is_usual"] for c in close] == [True, True]
    apart = rank(history(({"A": 1}, 1), ({"A": 1}, 9), ({"B": 1}, 60), ({"B": 1}, 70)))
    assert [(c["items"], c["is_usual"]) for c in apart] == [({"A": 1}, True), ({"B": 1}, False)]


@pytest.mark.parametrize("utc_hour,meal", [(2, "breakfast"), (7, "lunch"), (12, "snacks"), (15, "dinner"), (20, "dinner")])
def test_meals_use_indian_time(utc_hour, meal):
    assert meal_of(NOW.replace(hour=utc_hour)) == meal


def test_a_dish_that_left_the_menu_is_reported():
    """The database refuses to delete an ordered dish, so this rule is tested on its own."""
    user = {"default_budget": None}
    combination = {"items": {"D9": 1}, "times": 2, "last": NOW, "meal": "lunch", "is_usual": True, "is_last_order": True}
    result = _as_of_now(combination, user, {}, {"D9": "Old Dish"}, None)
    assert result.problems == ["Old Dish is no longer on the menu."] and result.items[0].current_price is None


# ---------- Real orders ----------

def test_several_orders_from_one_restaurant(new_user, sql):
    user, rice = new_user(), dish(sql, "Idli Sambar%")["id"]
    delivered(user, sql, {"D0001": 2, rice: 1}, days_ago=20)
    delivered(user, sql, {"D0001": 2, rice: 1}, days_ago=10)
    delivered(user, sql, {"D0001": 1}, days_ago=2)
    assert combos(user) == [({"D0001": 2, rice: 1}, 2, True, False), ({"D0001": 1}, 1, False, True)]
    place_ = usuals(user)[0]
    assert (place_["restaurant_name"], place_["order_count"]) == ("Chaat Hub 1", 3)
    assert [(f["dish_id"], f["times_ordered"], f["typical_quantity"]) for f in place_["favourite_dishes"]] == [("D0001", 3, 2), (rice, 2, 1)]


def test_one_order_is_a_last_order_but_not_a_usual(new_user, sql):
    user = new_user()
    delivered(user, sql, {"D0001": 1})
    assert combos(user) == [({"D0001": 1}, 1, False, True)]


def test_no_orders(new_user, client):
    assert usuals(new_user()) == []
    assert client.get("/api/usuals").status_code == 401


def test_two_equally_frequent_combinations(new_user, sql):
    user, other = new_user(), dish(sql, "Idli Sambar%")["id"]
    for days in (1, 5):
        delivered(user, sql, {"D0001": 1}, days_ago=days)
        delivered(user, sql, {other: 1}, days_ago=days + 1)
    assert [c[2] for c in combos(user)] == [True, True]


def test_cancelled_and_unfinished_orders_are_ignored(new_user, sql):
    user = new_user()
    add(user, "D0001")
    cancelled = place(user, preview(user)["confirmation_id"]).json()["order_id"]
    user.post(f"/orders/{cancelled}/cancel")
    rewind(sql, cancelled, 5 * DAY)  # long past its delivery time, but still cancelled
    add(user, "D0001")
    assert place(user, preview(user)["confirmation_id"]).status_code == 201  # on its way, not delivered yet
    assert usuals(user) == []


def test_restaurants_are_ranked_by_habit(new_user, sql):
    user, elsewhere = new_user(), pick(sql, "r.id = 'R085'")["id"]
    delivered(user, sql, {elsewhere: 1}, days_ago=1)
    delivered(user, sql, {"D0001": 1}, days_ago=8)
    delivered(user, sql, {"D0001": 1}, days_ago=9)
    assert [h["restaurant_id"] for h in usuals(user)] == ["R001", "R085"]


# ---------- History never overrides today's rules ----------

def only(user):
    return usuals(user)[0]["combinations"][0]


def test_closed_restaurant(new_user, sql):
    user = new_user()
    delivered(user, sql, {"D0001": 1})
    assert only(user)["problems"] == []
    try:
        sql("UPDATE restaurants SET is_open = false WHERE id = 'R001'")
        assert "closed" in only(user)["problems"][0]
    finally:
        sql("UPDATE restaurants SET is_open = true WHERE id = 'R001'")


@pytest.mark.parametrize("change,reason", [
    ({"diet": "veg"}, "does not fit the user's veg diet"), ({"allergens": ["fish"]}, "cannot verify"),
    ({"city": "Pune"}, "does not deliver to Pune")])
def test_profile_changed_since_the_order(new_user, sql, change, reason):
    user, chicken = new_user(), dish(sql, "Chettinad Chicken%")["id"]
    delivered(user, sql, {chicken: 1})
    user.put("/profile", json={"address": "Home", "city": "Bengaluru", "diet": "nonveg", "allergens": [], **change})
    assert any(reason in p for p in only(user)["problems"])
    assert add(user, chicken).status_code == 409  # and the cart agrees


def test_new_allergy(new_user, sql):
    user, rice = new_user(), dish(sql, "Lemon Rice%")["id"]
    delivered(user, sql, {rice: 1, "D0001": 1})
    user.put("/profile", json={"address": "Home", "city": "Bengaluru", "diet": "nonveg", "allergens": ["peanuts"]})
    problems = only(user)["problems"]
    assert len(problems) == 1 and "contains peanut" in problems[0]


def test_current_price_is_shown_not_the_old_one(new_user, sql):
    user = new_user()
    order = delivered(user, sql, {"D0001": 2})
    try:
        sql("UPDATE dishes SET price = 400 WHERE id = 'D0001'")
        assert (only(user)["current_total"], only(user)["items"][0]["current_price"]) == (800, 400)
        assert user.get(f"/orders/{order}").json()["total"] == 686  # the receipt stays as it was
    finally:
        sql("UPDATE dishes SET price = 343 WHERE id = 'D0001'")


def test_stated_budget_is_respected(new_user, sql):
    user = new_user()
    delivered(user, sql, {"D0001": 2})
    user.put("/cart/budget", json={"max_total": 500})
    assert "limit of ₹500" in only(user)["problems"][0]


def test_history_is_private(new_user, sql):
    a, b = new_user(), new_user()
    delivered(a, sql, {"D0001": 1})
    assert usuals(b) == [] and len(usuals(a)) == 1
