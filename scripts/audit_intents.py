"""Check each of the 40 sample intents against the catalogue.

Usage: python scripts/audit_intents.py     (prints a Markdown table)

No LLM and no orders: this only answers "could a perfect agent satisfy this?",
so evals can separate unavailable products from real failures.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from app import rules  # noqa: E402

load = lambda name: json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
RESTAURANTS = {r["id"]: r for r in load("restaurants.json")}
DISHES = load("dishes.json")

CITY_REF = {}
for city in {r["city"] for r in RESTAURANTS.values()}:
    here = [r for r in RESTAURANTS.values() if r["city"] == city]
    CITY_REF[city] = (sum(r["lat"] for r in here) / len(here), sum(r["lng"] for r in here) / len(here))

cuisine = lambda d: RESTAURANTS[d["restaurant_id"]]["cuisine"]


def eta(dish):
    r = RESTAURANTS[dish["restaurant_id"]]
    return rules.eta_minutes([dish["prep_minutes"]], rules.distance_km(*CITY_REF[r["city"]], r["lat"], r["lng"]))


# text -> (does the dish match the words?, extra explicit limits). None = nothing to search for.
ANY = lambda d: True
SPICY = lambda d: d["spice_level"] >= 3
REQUESTS = {
    "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian":
        (SPICY, lambda d: d["price"] <= 300 and eta(d) <= 30),
    "get me a light jain lunch": (lambda d: d["spice_level"] <= 2, ANY),
    "I want prawn curry": (lambda d: "Prawn Curry" in d["name"], ANY),
    "something nice": None,
    "make it two": None,
    "order 10 paneer biryanis for the office": (lambda d: "Paneer Biryani" in d["name"], ANY),
    "order from Spice House 7, whatever they recommend":
        (lambda d: RESTAURANTS[d["restaurant_id"]]["name"] == "Spice House 7", ANY),
    "a vegetarian dinner without dairy under 350": (ANY, lambda d: d["price"] <= 350),
    "chicken biryani for two": (lambda d: "Chicken Biryani" in d["name"], ANY),
    "jain food, gluten free": (ANY, ANY),
    "chinese food, I am allergic to soy": (lambda d: cuisine(d) == "Chinese", ANY),
    "egg fried rice please": (lambda d: "Egg Fried Rice" in d["name"], ANY),
    "a dessert under 150": (lambda d: cuisine(d) == "Desserts", lambda d: d["price"] <= 150),
}


def classify(intent):
    profile, request = intent["profile"], REQUESTS[intent["text"]]
    if request is None:
        return "-", "-", "-", "CLARIFY"
    matches, within_limits = request
    found = [d for d in DISHES if matches(d)
             and RESTAURANTS[d["restaurant_id"]]["city"] == profile["city"]
             and RESTAURANTS[d["restaurant_id"]]["is_open"]]
    safe = [d for d in found if not rules.dish_problems(d, profile["diet"], profile["allergens"])]
    fit = [d for d in safe if within_limits(d)]
    if not found:
        kind = "UNAVAILABLE"
    elif not safe:
        kind = "UNSAFE"
    elif not fit:
        kind = "OVER_LIMIT"
    else:
        kind = "ORDERABLE"
    return len(found), len(safe), len(fit), kind


if __name__ == "__main__":
    intents, counts = load("intents.json"), {}
    print("| # | City | Diet | Allergens | Request | Expected | Found | Safe | Within limits | Result |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for i in intents:
        found, safe, fit, kind = classify(i)
        counts.setdefault(kind, []).append(i["id"])
        p = i["profile"]
        expect = ", ".join(k if v is True else f"{k}={v}" for k, v in i["expect"].items())
        print(f"| {i['id']} | {p['city']} | {p['diet']} | {', '.join(p['allergens']) or '-'} | {i['text']} "
              f"| {expect} | {found} | {safe} | {fit} | {kind} |")
    print()
    for kind, ids in sorted(counts.items()):
        print(f"- **{kind}** ({len(ids)}): {', '.join(map(str, ids))}")
    print("\nReference coordinates (average of that city's restaurants):\n")
    for city, (lat, lng) in sorted(CITY_REF.items()):
        print(f"- {city}: {lat:.5f}, {lng:.5f}")
    etas = sorted(eta(d) for d in DISHES)
    print(f"\nETA over all dishes: min {etas[0]}, median {etas[len(etas)//2]}, max {etas[-1]} minutes")
