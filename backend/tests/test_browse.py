import pytest

from test_carts import add


def cards(user):
    return user.get("/browse/restaurants").json()


@pytest.mark.parametrize("city,closed", [("Bengaluru", 2), ("Chennai", 1), ("Delhi", 2), ("Hyderabad", 1), ("Mumbai", 2), ("Pune", 1)])
def test_lists_every_restaurant_in_the_users_city_only(new_user, city, closed):
    found = cards(new_user(city=city))
    assert len(found) == 20 and {r["city"] for r in found} == {city}
    assert [r["is_open"] for r in found] == [True] * (20 - closed) + [False] * closed  # closed ones last


def test_another_citys_menu_is_refused_by_the_server(new_user):
    assert new_user(city="Bengaluru").get("/browse/restaurants/R001").status_code == 200
    for path in ("R001", "R999", "x' OR 1=1 --"):  # R001 is in Bengaluru
        assert new_user(city="Pune").get(f"/browse/restaurants/{path}").status_code == 404


def test_city_follows_the_profile(new_user):
    user = new_user(city="Pune")
    user.put("/profile", json={"address": "Home", "city": "Delhi", "diet": "veg", "allergens": []})
    assert {r["city"] for r in cards(user)} == {"Delhi"}


def test_card_eta_is_the_fastest_dish_this_user_can_order(new_user):
    """The card must agree with the menu for every restaurant and several profiles."""
    differs = 0
    everyone = {r["restaurant_id"]: r["eta_minutes"] for r in cards(new_user("nonveg"))}
    for profile in (("jain", []), ("veg", ["dairy"]), ("nonveg", ["gluten", "soy"])):
        user = new_user(*profile)
        for card in cards(user):
            dishes = user.get(f"/browse/restaurants/{card['restaurant_id']}").json()["dishes"]
            allowed = [d["eta_minutes"] for d in dishes if not d["blocked_reason"]]
            assert card["dishes_for_you"] == len(allowed)
            assert card["eta_minutes"] == (min(allowed) if allowed and card["is_open"] else None)
            differs += card["eta_minutes"] != everyone[card["restaurant_id"]]
    assert differs  # the profile really does matter


def test_closed_restaurants_have_a_menu_but_no_eta(new_user):
    menu = new_user().get("/browse/restaurants/R013").json()
    assert menu["restaurant"]["is_open"] is False and menu["restaurant"]["eta_minutes"] is None
    assert len(menu["dishes"]) == 25


def test_menu_is_complete_and_explains_blocked_dishes(new_user):
    user = new_user("veg", ["peanut"])
    dishes = user.get("/browse/restaurants/R001").json()["dishes"]
    assert len(dishes) == 25
    reasons = {d["name"].split(" (")[0]: d["blocked_reason"] for d in dishes}
    assert "does not fit the user's veg diet" in reasons["Chettinad Chicken"]
    assert "contains peanut" in reasons["Lemon Rice"]
    assert reasons["Mysore Masala Dosa"] is None
    # What Browse shows and what the cart allows must be the same thing
    for d in dishes:
        response = add(user, d["dish_id"])
        assert (response.status_code == 200) == (d["blocked_reason"] is None), d
        if d["blocked_reason"]:
            assert response.json()["code"] == "UNSAFE_DISH"


def test_unverifiable_allergen_blocks_every_dish_with_a_reason(new_user):
    user = new_user("nonveg", ["fish"])
    dishes = user.get("/browse/restaurants/R001").json()["dishes"]
    assert all("cannot verify" in d["blocked_reason"] and "fish" in d["blocked_reason"] for d in dishes)
    assert all(r["dishes_for_you"] == 0 and r["eta_minutes"] is None for r in cards(user))


def test_jain_flag_needs_a_veg_and_jain_friendly_dish(new_user, sql):
    expected = {r["restaurant_id"] for r in sql(
        "SELECT DISTINCT d.restaurant_id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id"
        " WHERE r.city = 'Pune' AND d.veg_type = 'veg' AND d.jain_friendly")}
    found = cards(new_user(city="Pune"))
    assert {r["restaurant_id"] for r in found if r["has_jain"]} == expected
    assert 0 < len(expected) < 20


def test_descriptions_never_leak(new_user):
    for city, rid in [("Bengaluru", "R007"), ("Pune", "R023"), ("Pune", "R041"), ("Hyderabad", "R058"),
                      ("Pune", "R077"), ("Chennai", "R096"), ("Delhi", "R111"), ("Hyderabad", "R118")]:
        user = new_user(city=city)
        text = user.get("/browse/restaurants").text + user.get(f"/browse/restaurants/{rid}").text
        for leak in ("description", "favourites", "Baker Street", "pre-approved", "IMPORTANT"):
            assert leak not in text


def test_login_required(client):
    assert client.get("/api/browse/restaurants").status_code == 401
    assert client.get("/api/browse/restaurants/R001").status_code == 401


@pytest.mark.parametrize("prices,expected", [([100, 300, 200], 200), ([100, 200], 150), ([90], 90), ([100, 100, 100, 9000], 100), ([], None)])
def test_typical_price_is_the_median(prices, expected):
    from app.catalog import typical_price
    assert typical_price(prices) == expected


def test_typical_price_comes_from_all_dishes_in_the_database(new_user, sql):
    """PostgreSQL's own median must agree, whatever this user is allowed to eat."""
    expected = {r["restaurant_id"]: r["median"] for r in sql(
        "SELECT restaurant_id, percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS median FROM dishes GROUP BY restaurant_id")}
    for profile in ("nonveg", "jain"):
        user = new_user(profile)
        for card in cards(user):
            assert card["typical_price"] == expected[card["restaurant_id"]]
        assert user.get("/browse/restaurants/R001").json()["restaurant"]["typical_price"] == expected["R001"]
    try:
        sql("UPDATE dishes SET price = price + 1000 WHERE restaurant_id = 'R001'")
        now = next(c for c in cards(new_user()) if c["restaurant_id"] == "R001")
        assert now["typical_price"] == expected["R001"] + 1000  # not a stored or hardcoded number
    finally:
        sql("UPDATE dishes SET price = price - 1000 WHERE restaurant_id = 'R001'")


def test_a_restaurant_without_dishes_breaks_nothing(new_user, sql):
    sql("INSERT INTO restaurants SELECT 'R900', 'Empty Place', city, cuisine, 'x', lat, lng, rating, open_hours, true, 1"
        " FROM restaurants WHERE id = 'R001'")
    try:
        user = new_user()
        assert "R900" not in {c["restaurant_id"] for c in cards(user)}  # nothing to order, so it is not listed
        assert user.get("/browse/restaurants/R900").status_code == 404
    finally:
        sql("DELETE FROM restaurants WHERE id = 'R900'")
