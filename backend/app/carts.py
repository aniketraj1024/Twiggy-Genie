"""The user's active cart.

Every change locks the cart row and raises carts.version, which voids any confirmation
id issued for the earlier contents.
"""
from . import config, rules
from .catalog import DISH_ROWS, load_user
from .db import tx
from .errors import RuleError, not_found
from .schemas import Cart, CartItem, Problem

MAX_QUANTITY = 50


def lock_active_cart(conn, user_id) -> dict:
    """Get (or create) the active cart, locked until the transaction ends."""
    conn.execute(
        "INSERT INTO carts (user_id) VALUES (%s) ON CONFLICT (user_id) WHERE status = 'active' DO NOTHING", (user_id,))
    return conn.execute(
        "SELECT * FROM carts WHERE user_id = %s AND status = 'active' FOR UPDATE", (user_id,)).fetchone()


def load_items(conn, cart_id) -> list[dict]:
    """Cart lines joined with current dish and restaurant data."""
    return conn.execute(
        "SELECT x.*, ci.quantity FROM cart_items ci JOIN (" + DISH_ROWS + ") x ON x.dish_id = ci.dish_id"
        " WHERE ci.cart_id = %s ORDER BY ci.dish_id", (cart_id,)).fetchall()


def restaurant_problems(user: dict, row: dict) -> list[Problem]:
    problems = []
    if not row["is_open"]:
        problems.append(Problem(code="RESTAURANT_CLOSED", message=f"{row['restaurant_name']} is closed and cannot take orders."))
    if row["city"] != user["city"]:
        problems.append(Problem(code="OUT_OF_AREA", message=(
            f"{row['restaurant_name']} is in {row['city']} and does not deliver to {user['city']}.")))
    return problems


def dish_problems(user: dict, row: dict) -> list[Problem]:
    return [Problem(code="UNSAFE_DISH", message=m + ".") for m in rules.dish_problems(row, user["diet"], user["allergens"])]


def budget_problem(total: int, max_total: int | None) -> list[Problem]:
    if max_total is None or total <= max_total:
        return []
    return [Problem(code="BUDGET_EXCEEDED", message=(
        f"The total of ₹{total} is above the user's limit of ₹{max_total} for this order. "
        "Choose something cheaper, or ask the user whether to change the limit."))]


def build_cart(user: dict, cart: dict, rows: list[dict]) -> Cart:
    """Describe the cart and re-run EVERY rule against current data.

    view, preview and place all use this, so they can never disagree about what is allowed.
    """
    total = sum(r["price"] * r["quantity"] for r in rows)
    problems, eta, warnings = [], None, []
    if rows:
        first = rows[0]
        km = rules.distance_km(user["lat"], user["lng"], first["lat"], first["lng"])
        eta = rules.eta_minutes([r["prep_minutes"] for r in rows], km)
        problems = restaurant_problems(user, first) + [p for r in rows for p in dish_problems(user, r)]
        problems += budget_problem(total, cart["max_total"])
    if user["default_budget"] and total > user["default_budget"]:
        warnings.append(f"The total of ₹{total} is above the user's usual budget of ₹{user['default_budget']}.")
    if total > config.SECOND_CONFIRMATION_ABOVE:
        warnings.append(f"The total is above ₹{config.SECOND_CONFIRMATION_ABOVE}, so the user must confirm a second time.")
    return Cart(
        restaurant_id=rows[0]["restaurant_id"] if rows else None,
        restaurant_name=rows[0]["restaurant_name"] if rows else None,
        items=[CartItem(dish_id=r["dish_id"], name=r["name"], unit_price=r["price"], quantity=r["quantity"],
                        line_total=r["price"] * r["quantity"], veg_type=r["veg_type"],
                        spice_level=r["spice_level"], allergens=r["allergens"]) for r in rows],
        total=total, eta_minutes=eta, max_total=cart["max_total"], problems=problems, warnings=warnings,
    )


def raise_first(problems: list[Problem]) -> None:
    if problems:
        raise RuleError(problems[0].code, " ".join(p.message for p in problems))


def view_cart(user_id) -> Cart:
    with tx() as conn:
        user, cart = load_user(conn, user_id), lock_active_cart(conn, user_id)
        return build_cart(user, cart, load_items(conn, cart["id"]))


def set_budget(user_id, max_total: int | None) -> Cart:
    """Set the hard limit for this order.

    It has its own transaction on purpose: if the next step is refused for being over the
    limit, the limit must survive, or simply retrying without it would succeed.
    """
    with tx() as conn:
        user, cart = load_user(conn, user_id), lock_active_cart(conn, user_id)
        if cart["max_total"] != max_total:
            cart = conn.execute("UPDATE carts SET max_total = %s, version = version + 1 WHERE id = %s RETURNING *",
                                (max_total, cart["id"])).fetchone()
        return build_cart(user, cart, load_items(conn, cart["id"]))


def add_to_cart(user_id, dish_id: str, quantity: int = 1, mode: str = "add", max_total: int | None = None) -> Cart:
    """mode="add" adds to what is there; mode="set" sets the exact quantity, and 0 removes the dish."""
    if quantity < 0 or (mode == "add" and quantity == 0):
        raise RuleError("BAD_QUANTITY", 'Quantity must be at least 1. To remove a dish, use mode "set" with quantity 0.', 422)
    if max_total is not None:
        set_budget(user_id, max_total)

    with tx() as conn:
        user, cart = load_user(conn, user_id), lock_active_cart(conn, user_id)
        items = load_items(conn, cart["id"])
        current = next((r["quantity"] for r in items if r["dish_id"] == dish_id), 0)
        wanted = current + quantity if mode == "add" else quantity

        if wanted == 0:  # removing is always allowed, even from a closed restaurant
            if not current:
                raise not_found(f"Dish {dish_id} in the cart")
            conn.execute("DELETE FROM cart_items WHERE cart_id = %s AND dish_id = %s", (cart["id"], dish_id))
            if len(items) == 1:  # now empty, so the user may pick any restaurant
                conn.execute("UPDATE carts SET restaurant_id = NULL WHERE id = %s", (cart["id"],))
        else:
            dish = conn.execute(DISH_ROWS + " WHERE d.id = %s", (dish_id,)).fetchone()
            if not dish:
                raise not_found(f"Dish {dish_id}")
            raise_first(restaurant_problems(user, dish) + dish_problems(user, dish))
            if items and items[0]["restaurant_id"] != dish["restaurant_id"]:
                raise RuleError("DIFFERENT_RESTAURANT", (
                    f"The cart already has items from {items[0]['restaurant_name']}, and one order can only come from "
                    f"one restaurant. Nothing was changed. Ask the user before removing those items to order from "
                    f"{dish['restaurant_name']}."))
            if wanted > MAX_QUANTITY:
                raise RuleError("BAD_QUANTITY", f"At most {MAX_QUANTITY} of one dish can be ordered.", 422)
            if wanted > current:  # lowering a quantity must stay possible when over budget
                total = sum(r["price"] * r["quantity"] for r in items) + dish["price"] * (wanted - current)
                raise_first(budget_problem(total, cart["max_total"]))
            if not items:
                conn.execute("UPDATE carts SET restaurant_id = %s WHERE id = %s", (dish["restaurant_id"], cart["id"]))
            conn.execute(
                "INSERT INTO cart_items (cart_id, dish_id, restaurant_id, quantity) VALUES (%s, %s, %s, %s)"
                " ON CONFLICT (cart_id, dish_id) DO UPDATE SET quantity = EXCLUDED.quantity",
                (cart["id"], dish_id, dish["restaurant_id"], wanted))

        conn.execute("UPDATE carts SET version = version + 1 WHERE id = %s", (cart["id"],))
        return build_cart(user, cart, load_items(conn, cart["id"]))


def clear_cart(user_id) -> Cart:
    """Empty the cart and forget the stated budget."""
    with tx() as conn:
        user, cart = load_user(conn, user_id), lock_active_cart(conn, user_id)
        conn.execute("DELETE FROM cart_items WHERE cart_id = %s", (cart["id"],))
        cart = conn.execute(
            "UPDATE carts SET restaurant_id = NULL, max_total = NULL, version = version + 1 WHERE id = %s RETURNING *",
            (cart["id"],)).fetchone()
        return build_cart(user, cart, [])
