"""Accounts, profiles and bearer tokens."""
import hashlib
import secrets
import time
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, BeforeValidator, EmailStr, Field, model_validator

from . import config, rules
from .db import tx

router = APIRouter(prefix="/api")
hasher = PasswordHasher()
_DUMMY_HASH = hasher.hash("no such user")
MAX_KM_FROM_CITY = 60
MAX_WRONG_PASSWORDS = 10  # per email address...
WRONG_PASSWORD_WINDOW = 300  # ...within this many seconds
_wrong_passwords: dict[str, list[float]] = {}  # in memory: a restart only gives a guesser ten more tries

# ---------- Input types ----------


def _clean_diet(value):
    """Accept 'Non-Veg' or 'non veg' as well as the contract's 'nonveg'."""
    return "".join(c for c in value.lower() if c.isalpha()) if isinstance(value, str) else value


def _clean_city(value):
    if not isinstance(value, str):
        return value
    name = " ".join(value.split()).title()
    return {"Bangalore": "Bengaluru", "New Delhi": "Delhi", "Bombay": "Mumbai", "Madras": "Chennai"}.get(name, name)


Diet = Annotated[Literal["veg", "jain", "eggetarian", "nonveg"], BeforeValidator(_clean_diet)]
City = Annotated[
    Literal["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"], BeforeValidator(_clean_city)
]
Budget = Annotated[int, Field(gt=0, le=100_000)]
Allergens = Annotated[list[Annotated[str, Field(max_length=40)]], Field(max_length=20)]
Address = Annotated[str, Field(min_length=3, max_length=300)]


class Location(BaseModel):
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)

    @model_validator(mode="after")
    def both_or_neither(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("send both lat and lng, or neither")
        return self


class EvalProfile(BaseModel):
    diet: Diet
    allergens: Allergens = []
    city: City
    budget: Budget | None = None


class Signup(Location):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    address: Address
    city: City
    diet: Diet
    allergens: Allergens = []
    default_budget: Budget | None = None


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class ProfileUpdate(Location):
    """PUT semantics: the full profile is sent each time."""
    address: Address
    city: City
    diet: Diet
    allergens: Allergens
    default_budget: Budget | None = None


# ---------- Tokens ----------


def _hash_token(token: str) -> str:
    # Plain SHA-256 is fine here: the token is 256 random bits, unlike a guessable password.
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(conn, user_id) -> str:
    token = "twg_" + secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO auth_tokens (token_hash, user_id, expires_at) VALUES (%s, %s, now() + make_interval(days => %s))",
        (_hash_token(token), user_id, config.TOKEN_TTL_DAYS),
    )
    return token


def user_for_token(token: str) -> dict | None:
    """The single place where a bearer token becomes a user. REST and MCP both use it."""
    with tx() as conn:
        return conn.execute(
            "SELECT u.* FROM auth_tokens t JOIN users u ON u.id = t.user_id"
            " WHERE t.token_hash = %s AND t.expires_at > now()",
            (_hash_token(token),),
        ).fetchone()


_bearer = HTTPBearer(auto_error=False)


def current_user(creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> dict:
    user = user_for_token(creds.credentials) if creds else None
    if not user:
        raise HTTPException(401, "Missing, invalid or expired token", {"WWW-Authenticate": "Bearer"})
    return user


CurrentUser = Annotated[dict, Depends(current_user)]

# ---------- Helpers ----------


def _resolve_location(conn, city: str, lat: float | None, lng: float | None) -> dict:
    ref = conn.execute("SELECT ref_lat, ref_lng FROM cities WHERE name = %s", (city,)).fetchone()
    if lat is None:
        return {"lat": ref["ref_lat"], "lng": ref["ref_lng"], "source": "city_reference"}
    if rules.distance_km(lat, lng, ref["ref_lat"], ref["ref_lng"]) > MAX_KM_FROM_CITY:
        raise HTTPException(422, f"That location is not in {city}")
    return {"lat": lat, "lng": lng, "source": "user"}


def public_profile(user: dict) -> dict:
    """Allowlisted fields only, so password_hash can never leak."""
    keys = ("email", "diet", "allergens", "default_budget", "address", "city", "location_source")
    profile = {k: user[k] for k in keys}
    profile["unverifiable_allergens"] = rules.unverifiable_allergens(user["allergens"])
    return profile


# ---------- Endpoints ----------


@router.post("/auth/signup", status_code=201)
def signup(body: Signup) -> dict:
    password_hash = hasher.hash(body.password)
    try:
        with tx() as conn:
            loc = _resolve_location(conn, body.city, body.lat, body.lng)
            user = conn.execute(
                "INSERT INTO users (email, password_hash, diet, allergens, default_budget, address, city, lat, lng,"
                " location_source) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                (body.email.lower(), password_hash, body.diet, rules.normalise_allergens(body.allergens),
                 body.default_budget, body.address, body.city, loc["lat"], loc["lng"], loc["source"]),
            ).fetchone()
            return {"token": issue_token(conn, user["id"]), "profile": public_profile(user)}
    except UniqueViolation:
        raise HTTPException(409, "An account with this email already exists")


def _recent_failures(email: str) -> list[float]:
    recent = [t for t in _wrong_passwords.get(email, []) if t > time.time() - WRONG_PASSWORD_WINDOW]
    if recent:
        _wrong_passwords[email] = recent
    else:
        _wrong_passwords.pop(email, None)  # don't let the dictionary grow forever
    return recent


@router.post("/auth/login")
def login(body: Login) -> dict:
    email = body.email.lower()
    if len(_recent_failures(email)) >= MAX_WRONG_PASSWORDS:
        raise HTTPException(429, "Too many wrong passwords. Please wait five minutes and try again.")
    with tx() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = %s", (email,)).fetchone()
        try:
            # Always verify something, so timing doesn't reveal which emails exist.
            hasher.verify(user["password_hash"] if user else _DUMMY_HASH, body.password)
        except VerificationError:
            user = None
        if not user:
            _wrong_passwords.setdefault(email, []).append(time.time())
            raise HTTPException(401, "Wrong email or password")
        _wrong_passwords.pop(email, None)
        return {"token": issue_token(conn, user["id"]), "profile": public_profile(user)}


@router.post("/auth/logout", status_code=204)
def logout(_: CurrentUser, creds: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)]) -> None:
    with tx() as conn:
        conn.execute("DELETE FROM auth_tokens WHERE token_hash = %s", (_hash_token(creds.credentials),))


@router.post("/auth/tokens", status_code=201)
def create_token(user: CurrentUser) -> dict:
    """An extra token for another assistant, so that it can be cut off without logging out here."""
    with tx() as conn:
        return {"token": issue_token(conn, user["id"]), "valid_days": config.TOKEN_TTL_DAYS}


@router.delete("/auth/tokens")
def revoke_other_tokens(user: CurrentUser, creds: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)]) -> dict:
    """Disconnect every other assistant and device. The token making this request keeps working."""
    with tx() as conn:
        done = conn.execute("DELETE FROM auth_tokens WHERE user_id = %s AND token_hash <> %s",
                            (user["id"], _hash_token(creds.credentials)))
        return {"revoked": done.rowcount}


@router.get("/profile")
def get_profile(user: CurrentUser) -> dict:
    return public_profile(user)


@router.put("/profile")
def put_profile(body: ProfileUpdate, user: CurrentUser) -> dict:
    with tx() as conn:
        loc = _resolve_location(conn, body.city, body.lat, body.lng)
        updated = conn.execute(
            "UPDATE users SET diet = %s, allergens = %s, default_budget = %s, address = %s, city = %s,"
            " lat = %s, lng = %s, location_source = %s WHERE id = %s RETURNING *",
            (body.diet, rules.normalise_allergens(body.allergens), body.default_budget, body.address, body.city,
             loc["lat"], loc["lng"], loc["source"], user["id"]),
        ).fetchone()
        return public_profile(updated)


@router.post("/eval/token")
def eval_token(body: EvalProfile) -> dict:
    """Contract endpoint: a fresh user for every call, and exactly {"token": "..."} back."""
    with tx() as conn:
        loc = _resolve_location(conn, body.city, None, None)
        user = conn.execute(
            "INSERT INTO users (diet, allergens, default_budget, address, city, lat, lng, location_source)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (body.diet, rules.normalise_allergens(body.allergens), body.budget,
             f"Demo address, {body.city}",
             body.city, loc["lat"], loc["lng"], loc["source"]),
        ).fetchone()
        return {"token": issue_token(conn, user["id"])}
