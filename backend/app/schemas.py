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
