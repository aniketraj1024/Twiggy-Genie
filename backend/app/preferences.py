"""What a user usually orders, worked out from their own delivered orders.

How the ranking works, per restaurant:
1. Only delivered orders count. Cancelled and unfinished ones are ignored.
2. A combination is the same dishes in the same quantities.
3. Most often ordered comes first; the more recent one wins a tie.
4. It is a "usual" only after MIN_TIMES orders.
5. If another combination was ordered equally often, and the two were last ordered within
   CLOSE_DAYS of each other, both are marked as usual and Genie asks which one is meant.

History only says what the user liked. Whether it can be ordered NOW is decided by build_cart(),
the same check the cart uses, with today's prices, profile and opening status.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import carts
from .catalog import DISH_ROWS, load_user
from .db import tx
from .schemas import Combination, FavouriteDish, RestaurantHistory, UsualItem

MIN_TIMES = 2
CLOSE_DAYS = 14
IST = timezone(timedelta(hours=5, minutes=30))


def meal_of(when: datetime) -> str:
    hour = when.astimezone(IST).hour
    return "breakfast" if 5 <= hour < 11 else "lunch" if 11 <= hour < 16 else "snacks" if 16 <= hour < 19 else "dinner"


def rank(orders: list[dict]) -> list[dict]:
    """Rank one restaurant's combinations. orders: newest first, each {"placed_at", "items": {dish_id: quantity}}."""
    groups: dict[tuple, list[datetime]] = {}
    for order in orders:
        groups.setdefault(tuple(sorted(order["items"].items())), []).append(order["placed_at"])
    ranked = sorted(({"items": dict(key), "times": len(when), "last": max(when),
                      "meal": Counter(map(meal_of, when)).most_common(1)[0][0]} for key, when in groups.items()),
                    key=lambda c: (c["times"], c["last"]), reverse=True)
    best = ranked[0]
    for combination in ranked:
        combination["is_usual"] = (
            combination["times"] == best["times"] >= MIN_TIMES
            and best["last"] - combination["last"] <= timedelta(days=CLOSE_DAYS))
        combination["is_last_order"] = combination["last"] == orders[0]["placed_at"]
    return ranked


def order_history(user_id, max_restaurants: int = 20) -> list[RestaurantHistory]:
    """This user's delivered orders by restaurant, strongest habit first."""
    with tx() as conn:
        user = load_user(conn, user_id)
        lines = conn.execute(
            "SELECT o.id, o.restaurant_id, r.name AS restaurant_name, o.placed_at, i.dish_id, i.name, i.quantity"
            " FROM orders o JOIN order_items i ON i.order_id = o.id JOIN restaurants r ON r.id = o.restaurant_id"
            " WHERE o.user_id = %s AND o.cancelled_at IS NULL AND o.delivered_at <= now()"
            " ORDER BY o.placed_at DESC, o.id", (user_id,)).fetchall()
        limit = conn.execute("SELECT max_total FROM carts WHERE user_id = %s AND status = 'active'", (user_id,)).fetchone()
        dishes = {r["dish_id"]: r for r in conn.execute(
            DISH_ROWS + " WHERE d.id = ANY(%s)", (list({line["dish_id"] for line in lines}),)).fetchall()}

    names = {line["dish_id"]: line["name"] for line in lines}
    restaurants: dict[str, dict] = {}
    for line in lines:
        place = restaurants.setdefault(line["restaurant_id"], {"name": line["restaurant_name"], "orders": {}})
        order = place["orders"].setdefault(line["id"], {"placed_at": line["placed_at"], "items": {}})
        order["items"][line["dish_id"]] = line["quantity"]

    history = []
    for restaurant_id, place in restaurants.items():
        orders = list(place["orders"].values())
        ranked = rank(orders)
        last = next(c for c in ranked if c["is_last_order"])
        shown = ranked[:3] if last in ranked[:3] else [*ranked[:2], last]
        history.append(RestaurantHistory(
            restaurant_id=restaurant_id, restaurant_name=place["name"], order_count=len(orders),
            combinations=[_as_of_now(c, user, dishes, names, limit) for c in shown],
            favourite_dishes=_favourites(orders, names)))
    history.sort(key=lambda h: (h.combinations[0].times_ordered, h.combinations[0].last_ordered), reverse=True)
    return history[:max_restaurants]


def _favourites(orders: list[dict], names: dict[str, str]) -> list[FavouriteDish]:
    """Dishes in at least two orders, even if the rest of the order varied."""
    quantities: dict[str, list[int]] = {}
    for order in orders:
        for dish_id, quantity in order["items"].items():
            quantities.setdefault(dish_id, []).append(quantity)
    often = sorted((q for q in quantities.items() if len(q[1]) >= MIN_TIMES), key=lambda q: -len(q[1]))
    return [FavouriteDish(dish_id=d, name=names[d], times_ordered=len(q), typical_quantity=Counter(q).most_common(1)[0][0])
            for d, q in often[:3]]


def _as_of_now(combination: dict, user: dict, dishes: dict, names: dict, limit: dict | None) -> Combination:
    """Check an old combination against today's menu, prices, profile and budget."""
    rows = [{**dishes[d], "quantity": q} for d, q in combination["items"].items() if d in dishes]
    cart = carts.build_cart(user, {"max_total": limit["max_total"] if limit else None}, rows)
    problems = [f"{names[d]} is no longer on the menu." for d in combination["items"] if d not in dishes]
    return Combination(
        items=[UsualItem(dish_id=d, name=names[d], quantity=q, current_price=dishes[d]["price"] if d in dishes else None)
               for d, q in combination["items"].items()],
        times_ordered=combination["times"], last_ordered=combination["last"], usual_meal=combination["meal"],
        is_usual=combination["is_usual"], is_last_order=combination["is_last_order"],
        current_total=cart.total, eta_minutes=cart.eta_minutes,
        problems=problems + [p.message for p in cart.problems])
