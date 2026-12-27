"""Typed outputs shared by the REST API and (from Milestone 3) the MCP tools.

These are allowlists: a database column that is not listed here is never sent.
Restaurant descriptions are deliberately absent, because some contain prompt injections.
"""
from datetime import datetime

from pydantic import BaseModel


class Dish(BaseModel):
    dish_id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    rating: float
    prep_minutes: int
    eta_minutes: int


class Restaurant(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    distance_km: float


class RestaurantMatch(Restaurant):
    matching_dishes: list[Dish]
    matching_dish_count: int


class ProfileInfo(BaseModel):
    """What an assistant needs to know about the user. No address, email or id."""
    city: str
    diet: str
    allergens: list[str]
    usual_budget: int | None  # going over it is allowed, but the user should be told


class SearchResult(BaseModel):
    user: ProfileInfo
    restaurants: list[RestaurantMatch]
    total_restaurants: int
    hidden_by_profile: int  # dishes that matched the request but break the user's diet or allergies
    note: str | None = None


class Menu(BaseModel):
    restaurant: Restaurant
    dishes: list[Dish]
    hidden_by_profile: int
    note: str | None = None


# ---------- Browse tab (REST only; the MCP tools don't use these) ----------


class BrowseRestaurant(Restaurant):
    typical_price: int  # median price of all its dishes, whole rupees
    has_jain: bool  # at least one dish that is vegetarian and Jain-friendly
    dishes_for_you: int  # how many of its dishes this user may order
    eta_minutes: int | None  # fastest of those dishes; None if closed or nothing suits the user


class BrowseDish(Dish):
    blocked_reason: str | None  # why this user cannot have it


class BrowseMenu(BaseModel):
    restaurant: BrowseRestaurant
    dishes: list[BrowseDish]


class Problem(BaseModel):
    code: str
    message: str


class CartItem(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int
    veg_type: str
    spice_level: int
    allergens: list[str]


class Cart(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartItem]
    total: int
    eta_minutes: int | None
    max_total: int | None  # budget stated for this order: a hard limit
    problems: list[Problem]  # anything that would stop this cart from being ordered
    warnings: list[str]


class OrderPreview(BaseModel):
    confirmation_id: str
    expires_at: datetime
    restaurant_name: str
    items: list[CartItem]
    total: int
    eta_minutes: int
    address: str
    needs_second_confirmation: bool
    warnings: list[str]


class OrderItem(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int


class StatusStep(BaseModel):
    status: str
    at: datetime


class Order(BaseModel):
    order_id: str
    status: str
    restaurant_name: str
    items: list[OrderItem]
    total: int
    address: str
    eta_minutes: int  # the promise made when the order was placed
    minutes_left: int  # simulated minutes until delivery; 0 once delivered or cancelled
    can_cancel: bool
    history: list[StatusStep]


# ---------- Preference memory (REST and Genie; not an MCP tool) ----------


class UsualItem(BaseModel):
    dish_id: str
    name: str
    quantity: int
    current_price: int | None  # today's price, not the one paid then; None if it is no longer sold


class Combination(BaseModel):
    items: list[UsualItem]
    times_ordered: int
    last_ordered: datetime
    usual_meal: str  # breakfast, lunch, snacks or dinner, in Indian time
    is_usual: bool  # more than one can be true: then the user has to choose
    is_last_order: bool
    current_total: int
    eta_minutes: int | None
    problems: list[str]  # why it cannot be ordered now; empty means it can


class FavouriteDish(BaseModel):
    dish_id: str
    name: str
    times_ordered: int
    typical_quantity: int


class RestaurantHistory(BaseModel):
    restaurant_id: str
    restaurant_name: str
    order_count: int
    combinations: list[Combination]  # strongest first; always includes the last order
    favourite_dishes: list[FavouriteDish]
