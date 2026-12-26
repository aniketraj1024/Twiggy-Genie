import pytest

from app import rules

DISH = {"name": "Test", "veg_type": "veg", "jain_friendly": True, "allergens": []}


@pytest.mark.parametrize("diet,veg_type,jain,allowed", [
    ("veg", "veg", False, True), ("veg", "egg", False, False), ("veg", "nonveg", False, False),
    ("jain", "veg", True, True), ("jain", "veg", False, False), ("jain", "nonveg", True, False),
    ("eggetarian", "egg", False, True), ("eggetarian", "nonveg", False, False),
    ("nonveg", "nonveg", False, True), ("nonveg", "veg", False, True),
    ("something-new", "veg", True, False),
])
def test_diet(diet, veg_type, jain, allowed):
    assert rules.diet_allows(diet, veg_type, jain) is allowed


@pytest.mark.parametrize("raw,expected", [
    (["Peanuts"], ["peanut"]), (["tree nuts"], ["tree_nut"]), (["tree-nut"], ["tree_nut"]),
    (["nuts"], ["peanut", "tree_nut"]), (["milk", "dairy"], ["dairy"]),
    (["none", " "], []), (["Fish"], ["fish"]),
])
def test_normalise(raw, expected):
    assert rules.normalise_allergens(raw) == expected


def test_allergen_clash_is_blocked():
    assert rules.dish_problems({**DISH, "allergens": ["peanut", "soy"]}, "veg", ["soy"])
    assert rules.dish_problems({**DISH, "allergens": ["peanut"]}, "veg", ["soy"]) == []


def test_unlabelled_allergen_fails_safe():
    fish_fry = {"name": "Fish Fry", "veg_type": "nonveg", "jain_friendly": False, "allergens": []}
    assert "cannot verify" in rules.dish_problems(fish_fry, "nonveg", ["fish"])[0]


def test_eta_uses_slowest_dish_plus_travel():
    # 10 km * 1.3 / 25 km/h = 31.2 minutes
    assert rules.travel_minutes(10) == pytest.approx(31.2)
    assert rules.eta_minutes([10, 25], 10) == 57  # 56.2 rounded up


def test_distance_is_correct():
    # One degree of latitude is about 111.2 km
    assert rules.distance_km(12, 77, 13, 77) == pytest.approx(111.2, abs=0.1)
