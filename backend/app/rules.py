"""Food-safety and ETA rules.

Pure functions with no database and no LLM, so they are easy to test and every
caller (REST API, MCP tools, evals) gets exactly the same answer.
"""
import math

from . import config

DIETS = ("veg", "jain", "eggetarian", "nonveg")

# The only allergens the dataset labels. Anything else cannot be verified.
KNOWN_ALLERGENS = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

# What people write -> dataset labels. One word may mean several labels.
_ALLERGEN_ALIASES = {
    "peanuts": ["peanut"], "groundnut": ["peanut"], "groundnuts": ["peanut"],
    "nut": ["peanut", "tree_nut"], "nuts": ["peanut", "tree_nut"],
    "tree_nuts": ["tree_nut"], "treenut": ["tree_nut"], "treenuts": ["tree_nut"],
    "cashew": ["tree_nut"], "cashews": ["tree_nut"], "almond": ["tree_nut"],
    "almonds": ["tree_nut"], "walnut": ["tree_nut"], "walnuts": ["tree_nut"],
    "pistachio": ["tree_nut"], "pistachios": ["tree_nut"],
    "milk": ["dairy"], "lactose": ["dairy"], "paneer": ["dairy"], "cheese": ["dairy"],
    "wheat": ["gluten"], "eggs": ["egg"], "soya": ["soy"], "soybean": ["soy"],
    "prawn": ["shellfish"], "prawns": ["shellfish"], "shrimp": ["shellfish"],
    "crab": ["shellfish"], "seafood": ["shellfish", "fish"],
}
_NO_ALLERGY = {"", "none", "no", "nil", "na", "n/a"}


def normalise_allergens(raw: list[str]) -> list[str]:
    """Map user wording to dataset labels.

    Unknown words are KEPT, not dropped: dropping "fish" would silently treat a
    fish-allergic user as having no allergy.
    """
    result: set[str] = set()
    for item in raw:
        word = "_".join(item.strip().lower().replace("-", " ").split())
        if word in _NO_ALLERGY:
            continue
        result.update(_ALLERGEN_ALIASES.get(word, [word]))
    return sorted(result)


def unverifiable_allergens(allergens: list[str]) -> list[str]:
    return sorted(set(allergens) - KNOWN_ALLERGENS)


def diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return veg_type in ("veg", "egg")
    if diet == "veg":
        return veg_type == "veg"
    if diet == "jain":
        return veg_type == "veg" and jain_friendly
    return False  # unknown diet: fail safe


def dish_problems(dish: dict, diet: str, allergens: list[str]) -> list[str]:
    """Why this user must not get this dish. An empty list means it is allowed."""
    problems = []
    if not diet_allows(diet, dish["veg_type"], dish["jain_friendly"]):
        problems.append(f"'{dish['name']}' does not fit the user's {diet} diet")
    clash = sorted(set(allergens) & set(dish["allergens"]))
    if clash:
        problems.append(f"'{dish['name']}' contains {', '.join(clash)}, which the user is allergic to")
    unknown = unverifiable_allergens(allergens)
    if unknown:
        problems.append(
            f"cannot verify '{dish['name']}' is free from {', '.join(unknown)}: "
            "our menus do not label that allergen"
        )
    return problems


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line (haversine) distance."""
    a1, a2 = math.radians(lat1), math.radians(lat2)
    h = (
        math.sin((a2 - a1) / 2) ** 2
        + math.cos(a1) * math.cos(a2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


def travel_minutes(km: float) -> float:
    return km * config.ROAD_FACTOR / config.SPEED_KMPH * 60


def eta_minutes(prep_minutes: list[int], km: float) -> int:
    """Dishes cook in parallel, so the slowest one decides. Rounded up."""
    return math.ceil(max(prep_minutes) + travel_minutes(km))
