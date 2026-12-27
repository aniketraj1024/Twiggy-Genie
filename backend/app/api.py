"""REST routes. Thin on purpose: every rule lives in catalog, carts and orders."""
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from . import carts, catalog, orders, preferences
from .schemas import BrowseMenu, BrowseRestaurant, Cart, Menu, Order, OrderPreview, RestaurantHistory, SearchResult
from .users import Budget, CurrentUser, Diet

router = APIRouter(prefix="/api")

Spice = Annotated[int | None, Query(ge=0, le=5)]
Text = Annotated[str | None, Query(max_length=100)]
MaxPrice = Annotated[int | None, Query(gt=0)]


@router.get("/restaurants")
def search(
    user: CurrentUser, query: Text = None, cuisine: Text = None, diet: Diet | None = None,
    exclude_allergens: Annotated[list[str] | None, Query()] = None, max_price: MaxPrice = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[int | None, Query(gt=0)] = None, min_spice: Spice = None, max_spice: Spice = None,
    sort: Literal["rating", "price", "eta"] = "rating", limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> SearchResult:
    return catalog.search_restaurants(
        user["id"], query=query, cuisine=cuisine, diet=diet, exclude_allergens=exclude_allergens,
        max_price=max_price, min_rating=min_rating, max_eta_minutes=max_eta_minutes,
        min_spice=min_spice, max_spice=max_spice, sort=sort, limit=limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
def menu(
    restaurant_id: str, user: CurrentUser, query: Text = None, max_price: MaxPrice = None,
    min_spice: Spice = None, max_spice: Spice = None,
) -> Menu:
    return catalog.get_menu(user["id"], restaurant_id, query=query, max_price=max_price,
                            min_spice=min_spice, max_spice=max_spice)


@router.get("/browse/restaurants")
def browse(user: CurrentUser) -> list[BrowseRestaurant]:
    """Every restaurant in the user's own city, open or closed."""
    return catalog.browse_restaurants(user["id"])


@router.get("/browse/restaurants/{restaurant_id}")
def browse_menu(restaurant_id: str, user: CurrentUser) -> BrowseMenu:
    return catalog.browse_menu(user["id"], restaurant_id)


class AddItem(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=0, le=carts.MAX_QUANTITY)
    mode: Literal["add", "set"] = "add"
    max_total: Budget | None = None


class BudgetLimit(BaseModel):
    max_total: Budget | None


@router.get("/cart")
def view_cart(user: CurrentUser) -> Cart:
    return carts.view_cart(user["id"])


@router.post("/cart/items")
def add_item(body: AddItem, user: CurrentUser) -> Cart:
    return carts.add_to_cart(user["id"], body.dish_id, body.quantity, body.mode, body.max_total)


@router.put("/cart/budget")
def set_cart_budget(body: BudgetLimit, user: CurrentUser) -> Cart:
    return carts.set_budget(user["id"], body.max_total)


@router.delete("/cart")
def clear_cart(user: CurrentUser) -> Cart:
    return carts.clear_cart(user["id"])


class PreviewRequest(BaseModel):
    max_total: Budget | None = None


class PlaceRequest(BaseModel):
    confirmation_id: str = Field(max_length=100)
    second_confirmation_id: str | None = Field(None, max_length=100)


@router.post("/orders/preview")
def preview_order(user: CurrentUser, body: PreviewRequest = PreviewRequest()) -> OrderPreview:
    return orders.preview_order(user["id"], body.max_total)


@router.post("/orders", status_code=201)
def place_order(body: PlaceRequest, user: CurrentUser) -> Order:
    return orders.place_order(user["id"], body.confirmation_id, body.second_confirmation_id)


@router.get("/orders")
def list_orders(user: CurrentUser) -> list[Order]:
    return orders.list_orders(user["id"])


@router.get("/usuals")
def usual_orders(user: CurrentUser) -> list[RestaurantHistory]:
    """What this user tends to order, checked against today's menu and rules."""
    return preferences.order_history(user["id"])


@router.get("/orders/{order_id}")
def track_order(order_id: str, user: CurrentUser) -> Order:
    return orders.track_order(user["id"], order_id)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, user: CurrentUser) -> Order:
    return orders.cancel_order(user["id"], order_id)
