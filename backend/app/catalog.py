"""Restaurant search and menus.

A city has at most 500 dishes, so we load the city's dishes with one query and filter
in Python. That lets search use the very same dish_problems() rule as the cart does.
"""
import re
from statistics import median

from . import rules
from .db import tx
from .errors import not_found
from .schemas import BrowseDish, BrowseMenu, BrowseRestaurant, Dish, Menu, ProfileInfo, Restaurant, RestaurantMatch, SearchResult

# Explicit columns: r.description is never selected.
DISH_ROWS = """
    SELECT d.id AS dish_id, d.name, d.price, d.veg_type, d.jain_friendly, d.spice_level, d.allergens,
           d.rating, d.prep_minutes, r.id AS restaurant_id, r.name AS restaurant_name, r.city, r.cuisine,
           r.rating AS restaurant_rating, r.is_open, r.open_hours, r.lat, r.lng
    FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id
"""

SORTS = {
    "rating": lambda row: (-row["rating"], row["price"], row["dish_id"]),
    "price": lambda row: (row["price"], -row["rating"], row["dish_id"]),
    "eta": lambda row: (row["eta_minutes"], -row["rating"], row["dish_id"]),
}


def load_user(conn, user_id) -> dict:
    """Read the profile inside the current transaction, and stop it changing until we finish."""
    return conn.execute("SELECT * FROM users WHERE id = %s FOR SHARE", (user_id,)).fetchone()


def add_distance(row: dict, user: dict) -> None:
    row["distance_km"] = rules.distance_km(user["lat"], user["lng"], row["lat"], row["lng"])
    row["eta_minutes"] = rules.eta_minutes([row["prep_minutes"]], row["distance_km"])


def restaurant_of(row: dict) -> dict:
    return {
        "restaurant_id": row["restaurant_id"], "name": row["restaurant_name"], "city": row["city"],
        "cuisine": row["cuisine"], "rating": row["restaurant_rating"], "is_open": row["is_open"],
        "open_hours": row["open_hours"], "distance_km": round(row["distance_km"], 1),
    }


def _matches_text(query: str, *fields: str) -> bool:
    """Every word must appear in the SAME field.

    Otherwise "chicken biryani" would match a chicken roll sold at "Biryani Hub 96".
    """
    words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in query.lower().split()]
    return any(all(w in field.lower() for w in words) for field in fields)


def _names_a_dish(conn, query: str | None) -> bool:
    """Is this the name of a dish we sell in any city? Then restaurant names must not match it:
    "dosa" should not return the parathas of "Dosa Co 25"."""
    names = conn.execute("SELECT DISTINCT name FROM dishes").fetchall() if query else []
    return any(_matches_text(query, r["name"]) for r in names)


def _wanted(row, *, query, dish_only, cuisine, max_price, min_rating, max_eta_minutes, min_spice, max_spice) -> bool:
    return (
        (not query or _matches_text(query, row["name"], *([] if dish_only else [row["restaurant_name"], row["cuisine"]])))
        and (not cuisine or _matches_text(cuisine, row["cuisine"]))
        and (max_price is None or row["price"] <= max_price)
        and (min_rating is None or row["rating"] >= min_rating)
        and (max_eta_minutes is None or row["eta_minutes"] <= max_eta_minutes)
        and (min_spice is None or row["spice_level"] >= min_spice)
        and (max_spice is None or row["spice_level"] <= max_spice)
    )


def _is_safe(row: dict, user: dict, diet: str | None, exclude_allergens: list[str]) -> bool:
    if rules.dish_problems(row, user["diet"], user["allergens"]):
        return False
    # Extra limits for this request can only narrow the profile, never relax it.
    return not rules.dish_problems(row, diet or user["diet"], exclude_allergens)


def _note(user: dict, shown: int, hidden: int, nothing_matched: str) -> str | None:
    unknown = rules.unverifiable_allergens(user["allergens"])
    if unknown:
        return (f"The user is allergic to {', '.join(unknown)}, which our menus do not label, "
                "so no dish can be confirmed safe.")
    if shown:
        return None
    if hidden:
        return f"{hidden} dishes matched, but all of them break the user's diet or allergies."
    return nothing_matched


def open_cuisines(city: str) -> list[str]:
    with tx() as conn:
        rows = conn.execute("SELECT DISTINCT cuisine FROM restaurants WHERE city = %s AND is_open ORDER BY cuisine", (city,))
        return [r["cuisine"] for r in rows]


def _words(text: str) -> str:
    """Lowercase words without plural s, padded so that whole phrases can be found with "in"."""
    return " " + " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z]+", text.lower())) + " "


def unmet_requests(user_id, message: str) -> list[str]:
    """Dishes or cuisines the user named that they cannot have, with the reason.

    Worked out by code, so that the agent cannot overlook it and quietly serve something else.
    """
    with tx() as conn:
        user = load_user(conn, user_id)
        rows = conn.execute(DISH_ROWS + " WHERE r.city = %s AND r.is_open", (user["city"],)).fetchall()
        names = [r["name"].split(" (")[0] for r in conn.execute("SELECT DISTINCT name FROM dishes").fetchall()]
        cuisines = [r["cuisine"] for r in conn.execute("SELECT DISTINCT cuisine FROM restaurants").fetchall()]
    # "Hyderabadi Chicken Biryani" should also be found as "chicken biryani". "Healthy" is left out: it is a wish, too.
    phrases = {*names, *(" ".join(n.split()[-2:]) for n in names), *cuisines} - {"Healthy"}
    text, problems = _words(message), []
    for restaurant in {r["restaurant_name"] for r in rows}:  # "Biryani Express" is a place, not a wish for biryani
        text = text.replace(_words(restaurant), " | ")
    for phrase in sorted(phrases, key=lambda p: (-len(p.split()), p)):  # longest first: "egg fried rice" before "fried rice"
        if _words(phrase) not in text:
            continue
        text = text.replace(_words(phrase), " | ")
        found = [r for r in rows if _words(phrase) in _words(r["name"]) or phrase == r["cuisine"]]
        if not found:
            problems.append(f"{phrase} is not sold at any open restaurant in {user['city']}")
        elif not any(_is_safe(r, user, None, []) for r in found):
            problems.append(f"every {phrase} in {user['city']} breaks the user's diet or allergies")
    return problems


def search_restaurants(
    user_id, *, query: str | None = None, cuisine: str | None = None, diet: str | None = None,
    exclude_allergens: list[str] | None = None, max_price: int | None = None, min_rating: float | None = None,
    max_eta_minutes: int | None = None, min_spice: int | None = None, max_spice: int | None = None,
    sort: str = "rating", limit: int = 5, dishes_per_restaurant: int = 5,
) -> SearchResult:
    """Open restaurants in the user's city that serve at least one suitable dish."""
    extra = rules.normalise_allergens(exclude_allergens or [])
    with tx() as conn:
        user = load_user(conn, user_id)
        rows = conn.execute(DISH_ROWS + " WHERE r.city = %s AND r.is_open", (user["city"],)).fetchall()
        dish_only = _names_a_dish(conn, query)
    for row in rows:
        add_distance(row, user)

    matched = [r for r in rows if _wanted(
        r, query=query, dish_only=dish_only, cuisine=cuisine, max_price=max_price, min_rating=min_rating,
        max_eta_minutes=max_eta_minutes, min_spice=min_spice, max_spice=max_spice)]
    nothing = f"Nothing at an open restaurant in {user['city']} matches this request."
    if query and not any(_matches_text(query, r["name"], *([] if dish_only else [r["restaurant_name"], r["cuisine"]])) for r in rows):
        # Tell "no such name" apart from "the other filters are too strict"
        nothing += (f" No dish, restaurant or cuisine there is called '{query}'. 'query' only matches names: "
                    "for a taste or a need, leave it out and use the other filters.")
    safe = sorted((r for r in matched if _is_safe(r, user, diet, extra)), key=SORTS[sort])

    by_restaurant: dict[str, list[dict]] = {}  # keeps the order of each restaurant's best dish
    for row in safe:
        by_restaurant.setdefault(row["restaurant_id"], []).append(row)

    return SearchResult(
        user=ProfileInfo(city=user["city"], diet=user["diet"], allergens=user["allergens"], usual_budget=user["default_budget"]),
        restaurants=[
            RestaurantMatch(**restaurant_of(group[0]), matching_dishes=[Dish(**d) for d in group[:dishes_per_restaurant]],
                            matching_dish_count=len(group))
            for group in list(by_restaurant.values())[:limit]
        ],
        total_restaurants=len(by_restaurant),
        hidden_by_profile=len(matched) - len(safe),
        note=_note(user, len(safe), len(matched) - len(safe), nothing),
    )


def get_menu(
    user_id, restaurant_id: str, *, query: str | None = None, max_price: int | None = None,
    min_spice: int | None = None, max_spice: int | None = None,
) -> Menu:
    """One restaurant's dishes that suit the user. Works for closed restaurants too (is_open says so)."""
    with tx() as conn:
        user = load_user(conn, user_id)
        rows = conn.execute(DISH_ROWS + " WHERE r.id = %s ORDER BY d.id", (restaurant_id,)).fetchall()
        dish_only = _names_a_dish(conn, query)
    if not rows:
        raise not_found(f"Restaurant {restaurant_id}")
    for row in rows:
        add_distance(row, user)
    matched = [r for r in rows if _wanted(
        r, query=query, dish_only=dish_only, cuisine=None, max_price=max_price, min_rating=None, max_eta_minutes=None,
        min_spice=min_spice, max_spice=max_spice)]
    safe = [r for r in matched if _is_safe(r, user, None, [])]
    return Menu(
        restaurant=Restaurant(**restaurant_of(rows[0])), dishes=[Dish(**d) for d in safe],
        hidden_by_profile=len(matched) - len(safe),
        note=_note(user, len(safe), len(matched) - len(safe), "No dish here matches these filters."),
    )


# ---------- Browse tab: everything in the user's own city, with nothing hidden ----------


def typical_price(prices: list[int]) -> int | None:
    """The middle price, so that one very dear or very cheap dish hardly matters. None without dishes.

    We don't show the dataset's price_band: in Bengaluru, band 3 restaurants are cheaper than band 2.
    """
    return round(median(prices)) if prices else None


def _browse_card(rows: list[dict], user: dict) -> BrowseRestaurant:
    """rows: every dish of one restaurant."""
    suitable = [r for r in rows if _is_safe(r, user, None, [])]
    first = rows[0]
    return BrowseRestaurant(
        **restaurant_of(first), typical_price=typical_price([r["price"] for r in rows]), dishes_for_you=len(suitable),
        has_jain=any(rules.diet_allows("jain", r["veg_type"], r["jain_friendly"]) for r in rows),
        eta_minutes=min((r["eta_minutes"] for r in suitable), default=None) if first["is_open"] else None)


def browse_restaurants(user_id) -> list[BrowseRestaurant]:
    """Open restaurants first, best rated first."""
    with tx() as conn:
        user = load_user(conn, user_id)
        rows = conn.execute(DISH_ROWS + " WHERE r.city = %s ORDER BY d.id", (user["city"],)).fetchall()
    menus: dict[str, list[dict]] = {}
    for row in rows:
        add_distance(row, user)
        menus.setdefault(row["restaurant_id"], []).append(row)
    return sorted((_browse_card(menu, user) for menu in menus.values()), key=lambda r: (not r.is_open, -r.rating, r.name))


def browse_menu(user_id, restaurant_id: str) -> BrowseMenu:
    """The complete menu. Dishes the user cannot have are included, with the reason."""
    with tx() as conn:
        user = load_user(conn, user_id)
        rows = conn.execute(DISH_ROWS + " WHERE r.id = %s AND r.city = %s ORDER BY d.name, d.price, d.id",
                            (restaurant_id, user["city"])).fetchall()
    if not rows:  # a restaurant in another city looks the same as one that does not exist
        raise not_found(f"Restaurant {restaurant_id} in {user['city']}")
    for row in rows:
        add_distance(row, user)
    return BrowseMenu(restaurant=_browse_card(rows, user), dishes=[
        BrowseDish(**row, blocked_reason="; ".join(rules.dish_problems(row, user["diet"], user["allergens"])) or None)
        for row in rows])
