"""D0001 is a veg dish at R001 (Bengaluru), price 343, with no allergens."""
from concurrent.futures import ThreadPoolExecutor

import pytest


def add(user, dish_id, quantity=1, **extra):
    return user.post("/cart/items", json={"dish_id": dish_id, "quantity": quantity, **extra})


def pick(sql, where, city="Bengaluru"):
    """A dish from an open restaurant in the city that satisfies an SQL condition."""
    return sql(f"SELECT d.* FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id"
               f" WHERE r.city = %s AND r.is_open AND {where} ORDER BY d.id LIMIT 1", (city,))[0]


def refused(response, code):
    assert response.status_code == 409, response.text
    assert response.json()["code"] == code, response.text


def test_add_make_it_two_and_remove(new_user):
    user = new_user("veg")
    assert add(user, "D0001").json()["total"] == 343
    cart = add(user, "D0001", 2, mode="set").json()
    assert (cart["items"][0]["quantity"], cart["total"], cart["restaurant_id"]) == (2, 686, "R001")
    assert add(user, "D0001").json()["items"][0]["quantity"] == 3
    empty = add(user, "D0001", 0, mode="set").json()
    assert (empty["items"], empty["total"], empty["restaurant_id"], empty["eta_minutes"]) == ([], 0, None, None)


def test_cart_eta_uses_the_slowest_dish(new_user, sql):
    user = new_user()
    add(user, "D0001")
    slow = sql("SELECT id FROM dishes WHERE restaurant_id = 'R001' ORDER BY prep_minutes DESC LIMIT 1")[0]["id"]
    cart = add(user, slow).json()
    menu = {d["dish_id"]: d["eta_minutes"] for d in user.get("/restaurants/R001/menu").json()["dishes"]}
    assert cart["eta_minutes"] == max(menu["D0001"], menu[slow]) == menu[slow]


@pytest.mark.parametrize("allergen", ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"])
def test_every_allergen_is_blocked(new_user, sql, allergen):
    city = "Chennai" if allergen == "shellfish" else "Bengaluru"
    dish = pick(sql, f"'{allergen}' = ANY(d.allergens)", city)
    user = new_user("nonveg", [allergen], city)
    refused(add(user, dish["id"]), "UNSAFE_DISH")
    assert user.get("/cart").json()["items"] == []


@pytest.mark.parametrize("diet,where", [
    ("veg", "d.veg_type = 'egg'"), ("veg", "d.veg_type = 'nonveg'"), ("eggetarian", "d.veg_type = 'nonveg'"),
    ("jain", "d.veg_type = 'veg' AND NOT d.jain_friendly"),
])
def test_diet_is_enforced(new_user, sql, diet, where):
    refused(add(new_user(diet), pick(sql, where)["id"]), "UNSAFE_DISH")


def test_unlabelled_allergen_blocks_everything(new_user):
    refused(add(new_user("nonveg", ["fish"]), "D0001"), "UNSAFE_DISH")


def test_one_restaurant_per_cart_keeps_existing_items(new_user, sql):
    user = new_user()
    add(user, "D0001")
    other = pick(sql, "r.id <> 'R001'")["id"]
    refused(add(user, other), "DIFFERENT_RESTAURANT")
    assert [i["dish_id"] for i in user.get("/cart").json()["items"]] == ["D0001"]
    add(user, "D0001", 0, mode="set")
    assert add(user, other).status_code == 200  # allowed once the cart is empty


def test_closed_and_faraway_restaurants(new_user, sql):
    closed = sql("SELECT id FROM dishes WHERE restaurant_id = 'R013' LIMIT 1")[0]["id"]  # Bengaluru
    refused(add(new_user(), closed), "RESTAURANT_CLOSED")
    refused(add(new_user(city="Pune"), "D0001"), "OUT_OF_AREA")


def test_stated_budget_is_a_hard_limit_that_sticks(new_user):
    user = new_user("veg")
    refused(add(user, "D0001", 1, max_total=300), "BUDGET_EXCEEDED")
    refused(add(user, "D0001"), "BUDGET_EXCEEDED")  # retrying without the limit doesn't escape it
    assert add(user, "D0001", 1, max_total=343).status_code == 200  # exactly the limit is fine
    refused(add(user, "D0001"), "BUDGET_EXCEEDED")
    assert user.put("/cart/budget", json={"max_total": None}).json()["max_total"] is None
    assert add(user, "D0001").status_code == 200


def test_can_reduce_an_over_budget_cart(new_user):
    user = new_user()
    add(user, "D0001", 3)
    assert user.put("/cart/budget", json={"max_total": 400}).json()["problems"][0]["code"] == "BUDGET_EXCEEDED"
    assert add(user, "D0001", 2, mode="set").status_code == 200
    assert add(user, "D0001", 1, mode="set").json()["problems"] == []


def test_profile_budget_only_warns(new_user):
    cart = add(new_user(budget=100), "D0001").json()
    assert cart["problems"] == [] and "usual budget of ₹100" in cart["warnings"][0]


def test_profile_change_flags_existing_items(new_user, sql):
    user = new_user()
    add(user, pick(sql, "'gluten' = ANY(d.allergens)")["id"])
    user.put("/profile", json={"address": "Home", "city": "Bengaluru", "diet": "nonveg", "allergens": ["wheat"]})
    assert user.get("/cart").json()["problems"][0]["code"] == "UNSAFE_DISH"


@pytest.mark.parametrize("body,status", [
    ({"dish_id": "D9999"}, 404), ({"dish_id": "D0001", "quantity": 0}, 422), ({"dish_id": "D0001", "quantity": -1}, 422),
    ({"dish_id": "D0001", "quantity": 51}, 422), ({"dish_id": "D0001", "quantity": 0, "mode": "set"}, 404),
    ({"dish_id": "D0001", "mode": "wipe"}, 422), ({"dish_id": "D0001' OR 1=1 --"}, 404), ({}, 422),
])
def test_invalid_input(new_user, body, status):
    assert new_user().post("/cart/items", json=body).status_code == status


def test_quantity_cap_applies_to_the_sum(new_user):
    user = new_user()
    add(user, "D0001", 50)
    assert add(user, "D0001").json()["code"] == "BAD_QUANTITY"


def test_carts_are_private(new_user):
    a, b = new_user(), new_user()
    add(a, "D0001")
    assert b.get("/cart").json()["items"] == []
    b.delete("/cart")
    assert len(a.get("/cart").json()["items"]) == 1


def test_simultaneous_adds_are_not_lost(new_user):
    user = new_user()
    with ThreadPoolExecutor(8) as pool:
        assert all(r.status_code == 200 for r in pool.map(lambda _: add(user, "D0001"), range(16)))
    assert user.get("/cart").json()["items"][0]["quantity"] == 16


def test_login_required(client):
    assert client.get("/api/cart").status_code == 401
    assert client.post("/api/cart/items", json={"dish_id": "D0001"}).status_code == 401
