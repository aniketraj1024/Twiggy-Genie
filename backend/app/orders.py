"""Preview, place, track and cancel orders.

preview_order writes down exactly what the user was shown. place_order only succeeds if
that is still exactly what is in the cart, and every safety rule still passes.
"""
import hashlib
import json
import math
import secrets
from datetime import timedelta
from uuid import UUID

from . import config
from .carts import build_cart, load_items, lock_active_cart, raise_first, set_budget
from .catalog import load_user
from .db import tx
from .errors import RuleError, not_found
from .schemas import Order, OrderItem, OrderPreview, StatusStep

# ---------- Preview and place ----------


def _fingerprint(user: dict, cart: dict, rows: list[dict]) -> str:
    """Changes if anything the user agreed to changes: cart, prices, quantities or address."""
    agreed = {
        "cart": str(cart["id"]), "version": cart["version"],
        "items": sorted((r["dish_id"], r["quantity"], r["price"]) for r in rows),
        "deliver_to": [user["address"], user["city"], user["lat"], user["lng"]],
    }
    return hashlib.sha256(json.dumps(agreed, sort_keys=True).encode()).hexdigest()


def preview_order(user_id, max_total: int | None = None) -> OrderPreview:
    if max_total is not None:
        set_budget(user_id, max_total)
    with tx() as conn:
        user, cart = load_user(conn, user_id), lock_active_cart(conn, user_id)
        rows = load_items(conn, cart["id"])
        if not rows:
            raise RuleError("CART_EMPTY", "The cart is empty. Add a dish first.")
        view = build_cart(user, cart, rows)
        raise_first(view.problems)
        confirmation = conn.execute(
            "INSERT INTO confirmations (id, user_id, cart_id, cart_fingerprint, total, second_id, expires_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s)) RETURNING id, expires_at",
            ("cnf_" + secrets.token_urlsafe(24), user_id, cart["id"], _fingerprint(user, cart, rows),
             view.total, "cn2_" + secrets.token_urlsafe(24) if _is_large(view.total) else None,
             config.CONFIRMATION_TTL_MINUTES)).fetchone()
        return OrderPreview(
            confirmation_id=confirmation["id"], expires_at=confirmation["expires_at"],
            restaurant_name=view.restaurant_name, items=view.items, total=view.total, eta_minutes=view.eta_minutes,
            address=user["address"], needs_second_confirmation=_is_large(view.total),
            warnings=view.warnings)


def _is_large(total: int) -> bool:
    return total > config.SECOND_CONFIRMATION_ABOVE


def large_order_total(user_id, confirmation_id: str) -> int | None:
    """The total, if this confirmation is usable and large enough to need a second confirmation."""
    with tx() as conn:
        row = conn.execute(
            "SELECT total FROM confirmations WHERE id = %s AND user_id = %s AND used_at IS NULL AND expires_at > now()",
            (confirmation_id, user_id)).fetchone()
    return row["total"] if row and _is_large(row["total"]) else None


def place_order(user_id, confirmation_id: str, second_confirmation_id: str | None = None,
                approved_total: int | None = None) -> Order:
    """All checks and all writes happen in one transaction: either everything is saved or nothing is.

    A total above the limit needs ONE of:
    - approved_total: the amount the person approved in a prompt our server sent to them.
      Only server code may set this; it must never be exposed as a tool or API argument.
    - second_confirmation_id: a secret that is only revealed when the first attempt is refused,
      so a second step cannot be skipped or guessed.
    """
    with tx() as conn:
        user = load_user(conn, user_id)
        # FOR UPDATE: a second request with the same id waits here, then finds used_at set.
        confirmation = conn.execute(
            "SELECT *, expires_at <= now() AS expired FROM confirmations WHERE id = %s AND user_id = %s FOR UPDATE",
            (confirmation_id, user_id)).fetchone()
        if not confirmation:
            raise RuleError("CONFIRMATION_INVALID", "Unknown confirmation id. Call preview_order and show the user the result first.")
        if confirmation["used_at"]:
            raise RuleError("CONFIRMATION_USED", "This confirmation id was already used to place an order. Do not order again unless the user asks.")
        if confirmation["expired"]:
            raise RuleError("CONFIRMATION_EXPIRED", "This confirmation has expired. Preview the order again and ask the user to confirm.")

        cart = lock_active_cart(conn, user_id)
        rows = load_items(conn, cart["id"])
        if _fingerprint(user, cart, rows) != confirmation["cart_fingerprint"]:
            raise RuleError("CART_CHANGED", "The cart, prices or address changed after the preview. Preview the order again and ask the user to confirm.")
        view = build_cart(user, cart, rows)
        raise_first(view.problems)  # e.g. the restaurant closed, or a new allergy was added to the profile
        if (_is_large(view.total) and approved_total != view.total
                and second_confirmation_id != confirmation["second_id"]):
            raise RuleError("SECOND_CONFIRMATION_REQUIRED", (
                f"Not ordered yet. The total is ₹{view.total}, above ₹{config.SECOND_CONFIRMATION_ABOVE}. STOP and ask "
                "the user to confirm this amount again. Only after they reply yes, call place_order with the same "
                "confirmation_id and this second_confirmation_id."),
                second_confirmation_id=confirmation["second_id"], total=view.total)

        conn.execute("UPDATE confirmations SET used_at = now() WHERE id = %s", (confirmation_id,))
        conn.execute("UPDATE carts SET status = 'ordered' WHERE id = %s", (cart["id"],))
        order_id = conn.execute(
            "INSERT INTO orders (user_id, restaurant_id, confirmation_id, total, address, eta_minutes, placed_at,"
            " accepted_at, preparing_at, out_for_delivery_at, delivered_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, now(), now() + %s, now() + %s, now() + %s, now() + %s) RETURNING id",
            (user_id, view.restaurant_id, confirmation_id, view.total, user["address"], view.eta_minutes,
             *_timetable(max(r["prep_minutes"] for r in rows), view.eta_minutes))).fetchone()["id"]
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO order_items VALUES (%s, %s, %s, %s, %s)",
                            [(order_id, i.dish_id, i.name, i.unit_price, i.quantity) for i in view.items])
        return _load_order(conn, user_id, order_id)


# ---------- Order simulator ----------

STAGES = (("PLACED", "placed_at"), ("ACCEPTED", "accepted_at"), ("PREPARING", "preparing_at"),
          ("OUT_FOR_DELIVERY", "out_for_delivery_at"), ("DELIVERED", "delivered_at"))
CANCELLABLE = ("PLACED", "ACCEPTED", "PREPARING")


def _timetable(prep: int, eta: int) -> list[timedelta]:
    """When each later stage starts, measured from placing the order.

    The food leaves when the slowest dish is ready and arrives at the ETA we promised.
    """
    return [timedelta(minutes=m / config.SIMULATION_SPEED) for m in (prep * 0.1, prep * 0.2, prep, eta)]


def _to_order(row: dict, items: list[dict]) -> Order:
    """Work out the status from the stored timetable and the database clock."""
    end = row["cancelled_at"] or row["now"]
    history = [StatusStep(status=name, at=row[column]) for name, column in STAGES if row[column] <= end]
    if row["cancelled_at"]:
        history.append(StatusStep(status="CANCELLED", at=row["cancelled_at"]))
    status = history[-1].status
    finished = status in ("DELIVERED", "CANCELLED")
    # Taken from this order's own timetable, so changing SIMULATION_SPEED cannot affect old orders.
    share_left = (row["delivered_at"] - row["now"]) / (row["delivered_at"] - row["placed_at"])
    return Order(
        order_id=str(row["id"]), status=status, restaurant_name=row["restaurant_name"],
        items=[OrderItem(**i) for i in items], total=row["total"], address=row["address"],
        eta_minutes=row["eta_minutes"], minutes_left=0 if finished else math.ceil(row["eta_minutes"] * share_left),
        can_cancel=status in CANCELLABLE, history=history)


ORDER_ROWS = "SELECT o.*, r.name AS restaurant_name, now() AS now FROM orders o JOIN restaurants r ON r.id = o.restaurant_id"


def _load_order(conn, user_id, order_id, lock: str = "") -> Order:
    try:
        order_id = UUID(str(order_id))
    except ValueError:
        raise not_found("Order")
    # Filtering by user_id makes someone else's order look exactly like a missing one.
    row = conn.execute(ORDER_ROWS + " WHERE o.id = %s AND o.user_id = %s " + lock, (order_id, user_id)).fetchone()
    if not row:
        raise not_found("Order")
    return _to_order(row, _items(conn, order_id))


def _items(conn, order_id) -> list[dict]:
    return conn.execute("SELECT dish_id, name, unit_price, quantity FROM order_items WHERE order_id = %s ORDER BY dish_id",
                        (order_id,)).fetchall()


def list_orders(user_id, limit: int = 20) -> list[Order]:
    with tx() as conn:
        rows = conn.execute(ORDER_ROWS + " WHERE o.user_id = %s ORDER BY o.placed_at DESC LIMIT %s", (user_id, limit)).fetchall()
        return [_to_order(row, _items(conn, row["id"])) for row in rows]


def track_order(user_id, order_id: str | None = None) -> Order:
    """Without an order id, track the most recent order."""
    if order_id is None:
        latest = list_orders(user_id, limit=1)
        if not latest:
            raise not_found("Order")
        return latest[0]
    with tx() as conn:
        return _load_order(conn, user_id, order_id)


def cancel_order(user_id, order_id: str) -> Order:
    with tx() as conn:
        order = _load_order(conn, user_id, order_id, "FOR UPDATE OF o")
        if not order.can_cancel:
            reason = {"CANCELLED": "it is already cancelled", "DELIVERED": "it was already delivered"}.get(
                order.status, "it is already out for delivery")
            raise RuleError("CANNOT_CANCEL", f"This order cannot be cancelled because {reason}.")
        conn.execute("UPDATE orders SET cancelled_at = now() WHERE id = %s", (order.order_id,))
        return _load_order(conn, user_id, order_id)
