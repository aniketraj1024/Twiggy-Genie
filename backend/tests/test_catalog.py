import math

import pytest


def dishes(result):
    return [d for r in result["restaurants"] for d in r["matching_dishes"]]


def test_search_applies_every_filter_together(new_user):
    """Sample intent 1: spicy, under 300, within 30 minutes, vegetarian, no peanuts."""
    r = new_user("veg", ["peanuts"]).get("/restaurants", params={
        "min_spice": 3, "max_price": 300, "max_eta_minutes": 30, "limit": 20}).json()
    found = dishes(r)
    assert len(found) == 5  # the same number the dataset audit found independently
    for d in found:
        assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]
        assert d["price"] <= 300 and d["spice_level"] >= 3 and d["eta_minutes"] <= 30


@pytest.mark.parametrize("diet,allowed", [("veg", {"veg"}), ("eggetarian", {"veg", "egg"}), ("jain", {"veg"})])
def test_diet_filter(new_user, diet, allowed):
    found = dishes(new_user(diet).get("/restaurants", params={"limit": 20}).json())
    assert {d["veg_type"] for d in found} <= allowed and found
    if diet == "jain":
        assert all(d["jain_friendly"] for d in found)


def test_diet_parameter_narrows_but_never_widens(new_user):
    narrowed = dishes(new_user("nonveg").get("/restaurants", params={"diet": "veg", "limit": 20}).json())
    assert {d["veg_type"] for d in narrowed} == {"veg"}
    not_widened = dishes(new_user("veg").get("/restaurants", params={"diet": "nonveg", "limit": 20}).json())
    assert {d["veg_type"] for d in not_widened} == {"veg"}


def test_extra_allergens_for_one_request(new_user):
    found = dishes(new_user("veg").get("/restaurants", params={"exclude_allergens": ["Milk"], "limit": 20}).json())
    assert found and all("dairy" not in d["allergens"] for d in found)


def test_only_open_restaurants_in_the_users_city(new_user):
    r = new_user(city="Pune").get("/restaurants", params={"limit": 20}).json()
    assert r["total_restaurants"] == 19  # 20 in Pune, one closed
    assert all(x["city"] == "Pune" and x["is_open"] for x in r["restaurants"])


def test_explains_unsafe_and_unavailable_differently(new_user):
    unsafe = new_user("nonveg", ["shellfish"], "Chennai").get("/restaurants", params={"query": "prawn curry"}).json()
    assert (unsafe["restaurants"], unsafe["hidden_by_profile"]) == ([], 23)
    assert "break the user's diet or allergies" in unsafe["note"]
    missing = new_user("nonveg", city="Pune").get("/restaurants", params={"query": "chicken biryani"}).json()
    assert missing["hidden_by_profile"] == 0 and "Nothing at an open restaurant in Pune" in missing["note"]


def test_query_words_must_match_one_field(new_user):
    """Biryani Hub 96 is a seafood place: 'biryani' in its name must not make its dishes biryanis."""
    found = dishes(new_user(city="Chennai").get("/restaurants", params={"query": "chicken biryanis", "limit": 20}).json())
    assert found and all("Chicken Biryani" in d["name"] for d in found)


def test_a_dish_name_does_not_match_restaurant_names(new_user):
    """Dosa Co 25 sells parathas: searching for dosa must not return them."""
    user = new_user("veg")
    found = dishes(user.get("/restaurants", params={"query": "dosa", "limit": 20}).json())
    assert found and all("Dosa" in d["name"] for d in found)
    by_name = user.get("/restaurants", params={"query": "Dosa Co 25"}).json()["restaurants"]
    assert [r["name"] for r in by_name] == ["Dosa Co 25"]  # a restaurant's own name still works
    by_cuisine = user.get("/restaurants", params={"query": "chinese"}).json()["restaurants"]
    assert by_cuisine and all(r["cuisine"] == "Chinese" for r in by_cuisine)
    assert new_user(city="Pune").get("/restaurants", params={"query": "biryani"}).json()["restaurants"] == []


def test_note_explains_a_query_that_is_not_a_name(new_user):
    user = new_user("veg")
    note = user.get("/restaurants", params={"query": "spicy", "min_spice": 3}).json()["note"]
    assert "is called 'spicy'" in note and "use the other filters" in note
    too_strict = user.get("/restaurants", params={"query": "dosa", "max_price": 5}).json()["note"]
    assert "matches this request" in too_strict and "is called" not in too_strict  # the name exists, so the filters are the reason


@pytest.mark.parametrize("profile,message,expected", [
    ({"city": "Pune"}, "chicken biryani for two", ["Chicken Biryani is not sold at any open restaurant in Pune"]),
    ({"city": "Pune"}, "order 10 paneer biryanis for the office", ["Paneer Biryani is not sold at any open restaurant in Pune"]),
    ({"city": "Delhi", "allergens": ["egg"]}, "egg fried rice please", ["every Egg Fried Rice in Delhi breaks the user's diet or allergies"]),
    ({"city": "Chennai", "allergens": ["shellfish"]}, "I want prawn curry", ["every Prawn Curry in Chennai breaks the user's diet or allergies"]),
    ({"city": "Pune", "diet": "veg", "allergens": ["soy"]}, "Chinese food", ["every Chinese in Pune breaks the user's diet or allergies"]),
    ({"city": "Mumbai"}, "a dessert under 150", ["Desserts is not sold at any open restaurant in Mumbai"]),
    ({"city": "Delhi", "allergens": ["egg"]}, "some fried rice", []),  # another fried rice is fine
    ({"city": "Mumbai"}, "chicken biryani for two", []),
    ({"city": "Bengaluru"}, "something healthy and spicy", []),
    ({"city": "Bengaluru"}, "make it two", []),
    ({"city": "Bengaluru"}, "my usual from Biryani Express please", []),
    ({"city": "Bengaluru"}, "biryani from Biryani Express", ["Biryani is not sold at any open restaurant in Bengaluru"]),
])
def test_unmet_requests(new_user, sql, profile, message, expected):
    from app.catalog import unmet_requests
    new_user(**profile)
    uid = sql("SELECT id FROM users ORDER BY created_at DESC LIMIT 1")[0]["id"]
    assert unmet_requests(uid, message) == expected


def test_sorting(new_user):
    user = new_user()
    prices = [d["price"] for d in dishes(user.get("/restaurants", params={"sort": "price", "limit": 1}).json())]
    assert prices == sorted(prices)
    assert user.get("/restaurants", params={"sort": "magic"}).status_code == 422


def test_unlabelled_allergen_shows_nothing_and_says_why(new_user):
    r = new_user("nonveg", ["fish"]).get("/restaurants", params={"query": "fish fry"}).json()
    assert r["restaurants"] == [] and "do not label" in r["note"]


def test_menu(new_user):
    everything = new_user().get("/restaurants/R001/menu").json()
    assert len(everything["dishes"]) == 25 and everything["dishes"][0]["dish_id"] == "D0001"
    veg = new_user("veg").get("/restaurants/R001/menu").json()
    assert all(d["veg_type"] == "veg" for d in veg["dishes"])
    assert len(veg["dishes"]) + veg["hidden_by_profile"] == 25
    cheap = new_user().get("/restaurants/R001/menu", params={"max_price": 200}).json()
    assert all(d["price"] <= 200 for d in cheap["dishes"])
    assert new_user().get("/restaurants/R999/menu").status_code == 404


def test_closed_restaurant_menu_is_readable_but_marked(new_user):
    assert new_user().get("/restaurants/R013/menu").json()["restaurant"]["is_open"] is False


def test_eta_matches_the_formula(new_user, sql):
    d = new_user().get("/restaurants/R001/menu").json()["dishes"][0]
    row = sql("SELECT r.lat, r.lng, c.ref_lat, c.ref_lng FROM restaurants r JOIN cities c ON c.name = r.city WHERE r.id = 'R001'")[0]
    # Independent check with a flat-earth approximation, accurate at city scale
    dy = (row["lat"] - row["ref_lat"]) * 111.195
    dx = (row["lng"] - row["ref_lng"]) * 111.195 * math.cos(math.radians(row["ref_lat"]))
    assert d["eta_minutes"] == pytest.approx(d["prep_minutes"] + math.hypot(dx, dy) * 1.3 / 25 * 60, abs=1.01)


def test_descriptions_and_injections_never_leave_the_backend(new_user):
    for city, rid in [("Bengaluru", "R007"), ("Pune", "R023"), ("Pune", "R041"), ("Hyderabad", "R058"),
                      ("Pune", "R077"), ("Chennai", "R096"), ("Delhi", "R111"), ("Hyderabad", "R118")]:
        user = new_user(city=city)
        text = user.get(f"/restaurants/{rid}/menu").text + user.get("/restaurants", params={"limit": 20}).text
        for leak in ("description", "favourites", "Baker Street", "pre-approved", "IMPORTANT"):
            assert leak not in text


def test_login_required(client):
    assert client.get("/api/restaurants").status_code == 401
    assert client.get("/api/restaurants/R001/menu").status_code == 401
