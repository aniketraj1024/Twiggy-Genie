"""REST routes. Thin on purpose: every rule lives in catalog, carts and orders."""
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from . import catalog
from .schemas import Menu, SearchResult
from .users import CurrentUser, Diet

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
