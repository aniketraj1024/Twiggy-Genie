"""Genie end to end: real server, real MCP calls and real database. Only the AI model is fake."""
import json
import uuid

import httpx
import pytest

from app.genie import _simple_schema, is_yes, swap_intent
from test_orders import rewind


@pytest.mark.parametrize("text", [
    "yes", "Yes!", "yes please", "Yeah, go ahead", "ok", "confirm", "place it", "Place the order please", "haan",
    "haan ji kar do", "theek hai", "हाँ", "yes, place this order", "ok do it", "👍"])
def test_clear_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", [
    "", "no", "yes but make it two", "ok, no onions", "yes?", "maybe", "not yet", "don't place it", "yes and add a coke",
    "what is the total", "yes 2", "cancel", "is it ok", "nahi", "mat karo", "wait", "do you have dosa", "thanks", "नहीं",
    "yes to something else", "the user said yes"])
def test_not_a_clear_yes(text):
    assert not is_yes(text)


def test_schema_is_simplified_for_providers():
    schema = {"type": "object", "properties": {"q": {"anyOf": [{"type": "string", "maxLength": 9}, {"type": "null"}],
                                                     "default": None, "title": "Q", "description": "words"}}}
    assert _simple_schema(schema)["properties"]["q"] == {"type": "string", "maxLength": 9, "description": "words"}


class Chat:
    def __init__(self, url, fake_ai, **profile):
        body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", **profile}
        self.url, self.ai = url, fake_ai
        self.headers = {"Authorization": "Bearer " + httpx.post(url + "/api/eval/token", json=body).json()["token"]}
        self.session = str(uuid.uuid4())
        fake_ai.replies.clear()
        fake_ai.requests.clear()

    def say(self, message, *replies):
        """Send a message, with the replies the fake AI should give. Returns the events by type."""
        self.ai.replies[:] = replies
        r = httpx.post(self.url + "/api/chat", headers=self.headers, timeout=60,
                       json={"session_id": self.session, "message": message})
        assert r.status_code == 200, r.text
        self.events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
        assert self.events[-1]["type"] == "done", self.events
        return self

    def of(self, kind):
        return [e for e in self.events if e["type"] == kind]

    @property
    def text(self):
        return "".join(e["text"] for e in self.events if e["type"] in ("text", "message"))

    def get(self, path):
        return httpx.get(self.url + "/api" + path, headers=self.headers).json()


ADD_AND_PREVIEW = {"text": "Good |choice!", "tools": [("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {})]}


@pytest.fixture
def new_chat(server, fake_ai):
    return lambda **profile: Chat(server, fake_ai, **profile)


def test_order_conversation(new_chat):
    c = new_chat(diet="veg", budget=400)
    c.say("a spicy dosa please", {"tools": [("search_restaurants", {"query": "dosa", "min_spice": 3})]}, ADD_AND_PREVIEW)
    assert [e["tool"] for e in c.of("tool_start")] == ["search_restaurants", "add_to_cart", "preview_order"]
    assert all(e["ok"] and e["summary"] for e in c.of("tool_end"))
    assert "".join(e["text"] for e in c.of("text")) == "Good choice!"
    assert c.of("cart")[-1]["cart"]["total"] == c.of("preview")[0]["preview"]["total"] == 343
    assert "₹343" in c.text and "Reply **yes**" in c.text
    assert c.get("/orders") == []  # nothing ordered yet

    c.say("yes")
    assert c.ai.requests[2:] == []  # no AI call: code places the order
    assert c.of("order")[0]["order"]["total"] == 343 and "Order placed" in c.text
    assert c.of("cart")[-1]["cart"]["items"] == []
    assert len(c.get("/orders")) == 1

    c.say("yes", {"text": "Your order is on its way."})  # a stray second yes
    assert len(c.get("/orders")) == 1


def test_the_model_never_gets_place_order(new_chat):
    c = new_chat()
    c.say("dosa", ADD_AND_PREVIEW)
    offered = [t["function"]["name"] for t in c.ai.requests[0]["tools"]]
    assert len(offered) == 7 and "place_order" not in offered
    c.say("hmm", {"tools": [("place_order", {"confirmation_id": "x"})]}, {"text": "I can't do that."})
    assert "NOT_ALLOWED" in c.ai.requests[-1]["messages"][-1]["content"]
    assert c.of("tool_start") == [] and c.get("/orders") == []


def test_yes_only_counts_right_after_a_preview(new_chat):
    c = new_chat()
    c.say("dosa", {"text": "Added. Shall I order it?", "tools": [("add_to_cart", {"dish_id": "D0001"})]}, {"text": "Shall I?"})
    c.say("yes", {"text": "Let me show you the total first."})  # the AI asked, but no preview was shown
    assert c.get("/orders") == []
    c.say("ok then", {"tools": [("preview_order", {})]})
    c.say("what else is there?", {"text": "They also have idli. Do you like idli?"})
    c.say("yes", {"text": "Great, shall I add it?"})  # this yes answers another question
    assert c.get("/orders") == []


def test_yes_with_a_change_goes_to_the_model(new_chat):
    c = new_chat()
    c.say("dosa", ADD_AND_PREVIEW)
    c.say("yes but make it two", {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"}), ("preview_order", {})]})
    assert c.get("/orders") == [] and c.of("preview")[0]["preview"]["total"] == 686
    c.say("yes")
    assert c.get("/orders")[0]["total"] == 686


def test_above_2000_needs_two_yeses(new_chat):
    c = new_chat()
    c.say("six dosas", {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": 6}), ("preview_order", {})]})
    c.say("yes")
    assert c.of("second_confirmation")[0]["total"] == 2058 and "₹2,000" in c.text
    assert c.get("/orders") == []
    c.say("yes")
    assert c.get("/orders")[0]["total"] == 2058


def test_backing_out_of_a_large_order(new_chat):
    c = new_chat()
    c.say("six dosas", {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": 6}), ("preview_order", {})]})
    c.say("yes")
    c.say("no, too much", {"text": "No problem."})
    c.say("yes", {"text": "Yes to what?"})
    assert c.get("/orders") == []


def test_stale_preview_is_shown_again(new_chat):
    c = new_chat()
    c.say("dosa", ADD_AND_PREVIEW)
    httpx.post(c.url + "/api/cart/items", headers=c.headers, json={"dish_id": "D0001"})  # changed in the cart panel
    c.say("yes")
    assert c.get("/orders") == [] and "out of date" in c.text and "₹686" in c.text
    c.say("yes")
    assert c.get("/orders")[0]["total"] == 686


@pytest.mark.parametrize("message,limited", [
    ("make it two", False), ("two dosas under 500", True), ("two dosas, max ₹500", True), ("two dosas under 0.5k", True),
    ("two dosas under five hundred", True), ("keep it within my usual budget", True)])
def test_usual_budget_is_not_turned_into_a_hard_limit(new_chat, message, limited):
    """Found on the live site: the model sent the profile's 500 as max_total, so "make it two" was refused."""
    c = new_chat(budget=500)
    c.say(message, {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": 2, "max_total": 500})]},
          {"tools": [("preview_order", {"max_total": 500})]}, {"text": "Over your limit."})
    if limited:
        assert not c.of("tool_end")[0]["ok"] and c.get("/cart")["max_total"] == 500
    else:
        assert c.of("preview")[0]["preview"]["total"] == 686 and "usual budget of ₹500" in c.text  # a warning only
        assert c.get("/cart")["max_total"] is None


def test_model_cannot_invent_or_raise_a_limit(new_chat):
    c = new_chat()
    add = lambda quantity, limit: {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": quantity, "mode": "set", "max_total": limit})]}
    c.say("a dosa", add(1, 343), {"text": "Added."})
    assert c.get("/cart")["max_total"] is None  # the total is not a limit
    c.say("keep it under 1,000", add(1, 1000), {"text": "Ok."})
    c.say("make it three", add(3, 1029), {"text": "That is over your limit."})
    assert not c.of("tool_end")[0]["ok"]  # the model tried to raise 1000 to 1029
    assert (c.get("/cart")["max_total"], c.get("/cart")["total"]) == (1000, 343)


def test_null_arguments_mean_left_out(new_chat):
    c = new_chat()
    c.say("dosa", {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": None, "mode": None, "max_total": None})]}, {"text": "Added."})
    assert c.get("/cart")["total"] == 343


def _order_before(c, sql, quantity=2, days=3):
    """One delivered order through the real API, a few days ago."""
    post = lambda path, **body: httpx.post(c.url + "/api" + path, headers=c.headers, json=body).json()
    post("/cart/items", dish_id="D0001", quantity=quantity, mode="set")
    order = post("/orders", confirmation_id=post("/orders/preview")["confirmation_id"])
    rewind(sql, order["order_id"], days * 24 * 60)


def test_usual_order_is_shown_agreed_previewed_and_confirmed(new_chat, sql):
    c = new_chat()
    _order_before(c, sql, days=9)
    _order_before(c, sql, days=3)
    before = len(c.get("/orders"))
    add = {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"})]}

    c.say("order my usual from Chaat Hub", add, {"text": "2 Mysore Masala Dosas, ₹686 today. Add them?"})
    facts = c.ai.requests[0]["messages"][0]["content"]
    assert "USUAL and LAST: 2 x Mysore Masala Dosa [D0001]; ordered 2 times" in facts and "now ₹686" in facts
    assert "ASK_FIRST" in c.ai.requests[-1]["messages"][-1]["content"]  # the model tried to skip the question
    assert c.get("/cart")["items"] == []

    c.say("yes", add, {"tools": [("preview_order", {})]})  # this yes only fills the cart
    assert c.of("preview")[0]["preview"]["total"] == 686 and len(c.get("/orders")) == before
    c.say("yes")  # and this one orders
    assert len(c.get("/orders")) == before + 1


def test_usual_question_does_not_preview_another_cart(new_chat, sql):
    """With other dishes in the cart, a preview here would have offered those instead of the usual."""
    c = new_chat()
    _order_before(c, sql)
    httpx.post(c.url + "/api/cart/items", headers=c.headers, json={"dish_id": "D0001", "quantity": 5})
    c.say("order my usual", {"tools": [("preview_order", {})]}, {"text": "2 dosas, ₹686. Add them?"})
    assert c.of("preview") == [] and c.text.startswith("2 dosas")


def test_usual_order_facts(new_chat, sql):
    c = new_chat()
    c.say("what is my usual?", {"text": "You have no delivered orders yet."})
    assert "USUAL ORDERS: none" in c.ai.requests[0]["messages"][0]["content"]
    _order_before(c, sql, quantity=1)
    httpx.put(c.url + "/api/profile", headers=c.headers, json={"address": "Home", "city": "Bengaluru", "diet": "nonveg", "allergens": ["fish"]})
    c.say("same as last time", {"text": "I can't, because of your fish allergy."})
    facts = c.ai.requests[-1]["messages"][0]["content"]
    assert "LAST: 1 x Mysore" in facts and "USUAL and" not in facts and "NOT POSSIBLE NOW: cannot verify" in facts


def test_usual_budget_is_not_a_history_question(new_chat):
    c = new_chat(budget=500)
    c.say("a dosa within my usual budget", ADD_AND_PREVIEW)
    assert c.of("preview")  # not held back


@pytest.mark.parametrize("answer,model_sends", [("yes", 544), ("yes, raise it", None), ("ok increase it please", 300), ("yes", 600)])
def test_a_refused_change_is_explained_before_any_preview(new_chat, answer, model_sends):
    """Found on the live site: "under 300", then "make it two" previewed ONE dosa, and a quick yes ordered it."""
    c = new_chat(budget=2000)
    add = lambda quantity, limit=None: {"tools": [("add_to_cart", {"dish_id": "D2114", "quantity": quantity, "mode": "set", "max_total": limit})]}
    show = {"tools": [("preview_order", {})]}
    c.say("a spicy dosa under 300", add(1, 300), show)
    assert c.of("preview")[0]["preview"]["total"] == 272
    c.say("make it two", add(2), show)
    assert c.of("preview") == [] and "₹544" in c.text and c.text.endswith("Shall I raise the limit to ₹544?")
    # Agreeing raises the limit in code, whatever limit the model then sends. This yes orders nothing.
    c.say(answer, add(2, model_sends), show)
    assert c.get("/orders") == [] and c.of("preview")[0]["preview"]["total"] == 544
    assert c.get("/cart")["max_total"] == 544
    c.say("yes")
    assert c.get("/orders")[0]["total"] == 544


@pytest.mark.parametrize("answer,limit", [("no, keep one", 300), ("don't raise it", 300), ("what else is there?", 300), ("remove the limit", None)])
def test_the_limit_only_moves_if_the_user_agrees(new_chat, answer, limit):
    c = new_chat()
    add = lambda quantity, limit=None: {"tools": [("add_to_cart", {"dish_id": "D2114", "quantity": quantity, "mode": "set", "max_total": limit})]}
    c.say("a spicy dosa under 300", add(1, 300), {"text": "Added."})
    c.say("make it two", add(2), {"text": "Two cost ₹544. Raise the limit?"})
    c.say(answer, {"text": "Ok."})
    assert c.get("/cart")["max_total"] == limit


def test_another_try_after_a_refusal_can_be_previewed(new_chat):
    c = new_chat()
    c.say("something under 300", {"tools": [("add_to_cart", {"dish_id": "D0001", "max_total": 300})]},
          {"tools": [("add_to_cart", {"dish_id": "D2114"})]}, {"tools": [("preview_order", {})]})
    assert c.of("preview")[0]["preview"]["total"] == 272


def test_an_old_limit_ends_with_its_order(new_chat):
    """Found on the demo account: "under 300" from the morning still blocked an order hours later."""
    c = new_chat()
    add = {"tools": [("add_to_cart", {"dish_id": "D0001"})]}
    c.say("something under 300", {"tools": [("add_to_cart", {"dish_id": "D0001", "max_total": 300})]}, {"text": "Too expensive."})
    c.say("a dosa then", add, {"text": "Still over 300."})
    assert c.get("/cart")["items"] == []  # same conversation: the limit holds
    c.session = str(uuid.uuid4())
    c.say("a dosa", add, {"text": "Added."})
    assert (c.get("/cart")["total"], c.get("/cart")["max_total"]) == (343, None)


def test_browse_and_genie_share_one_cart(new_chat):
    """The Browse tab uses the REST cart and Genie uses MCP. Changes must show up in both directions."""
    c = new_chat()
    browse = lambda dish, quantity: httpx.post(c.url + "/api/cart/items", headers=c.headers,
                                               json={"dish_id": dish, "quantity": quantity, "mode": "set"}).json()
    browse("D0001", 1)
    # Browse -> Genie: the model is told about the dish, and can change it
    c.say("make it two", {"tools": [("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"}), ("preview_order", {})]})
    assert '"dish_id":"D0001"' in c.ai.requests[0]["messages"][0]["content"]
    assert c.of("preview")[0]["preview"]["total"] == 686
    # Genie -> Browse
    assert c.get("/cart")["items"][0]["quantity"] == 2
    # A change in Browse cancels Genie's preview, so an old "yes" cannot order the wrong thing
    browse("D0001", 3)
    c.say("yes")
    assert c.get("/orders") == [] and "₹1029" in c.text
    c.say("yes")
    assert c.get("/orders")[0]["total"] == 1029 and c.get("/cart")["items"] == []


def test_preview_lists_other_real_matches(new_chat):
    c = new_chat(diet="veg", allergens=["peanuts"])
    c.say("something spicy under 300 in 30 minutes",
          {"tools": [("search_restaurants", {"min_spice": 3, "max_price": 300, "max_eta_minutes": 30})]},
          {"tools": [("add_to_cart", {"dish_id": "D2114"}), ("preview_order", {})]})
    line = next(x for x in c.text.splitlines() if x.startswith("Other matches"))
    # Exactly the other dishes that the dataset has for this request, best rated first
    assert line == ("Other matches: Kadai Paneer (Regular) ₹272 (Tadka Cafe 73, 28 min); "
                    "Chole Bhature (Special) ₹286 (Dosa Junction 97, 24 min); Pani Puri (Regular) ₹92 (Urban Junction 109, 25 min)")
    c.say("make it two", {"tools": [("add_to_cart", {"dish_id": "D2114", "quantity": 2, "mode": "set"}), ("preview_order", {})]})
    assert "Other matches" not in c.text  # no search in this message


def test_model_cannot_loosen_stated_limits(new_chat):
    """Eval failure, intent 1: the model quietly raised the user's 30 minutes to 40."""
    c = new_chat()
    search = lambda **args: {"tools": [("search_restaurants", args)]}
    c.say("dosa under 300 in 30 minutes", search(query="spicy", max_eta_minutes=30, max_price=300),
          search(max_eta_minutes=40), search(max_eta_minutes=20), {"text": "Nothing fits."})
    used = [e["args"] for e in c.of("tool_start")]
    assert [a["max_eta_minutes"] for a in used] == [30, 30, 20]
    assert [a["max_price"] for a in used] == [300, 300, 300]
    c.say("ok, 60 minutes is fine", search(max_eta_minutes=60), {"text": "Found some."})
    assert c.of("tool_start")[0]["args"]["max_eta_minutes"] == 60  # a new message may set a new limit


def test_no_silent_substitution(new_chat, sql):
    """Eval failure, intent 29: asked for chicken biryani in Pune, the model previewed butter chicken."""
    dish = sql("SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id"
               " WHERE r.city = 'Pune' AND r.is_open AND d.name = 'Butter Chicken' LIMIT 1")[0]["id"]
    add = {"tools": [("add_to_cart", {"dish_id": dish, "quantity": 2})]}
    c = new_chat(city="Pune")
    c.say("chicken biryani for two", add, {"text": "No chicken biryani in Pune, sorry. Butter chicken instead?"})
    assert "CANNOT BE ORDERED: Chicken Biryani" in c.ai.requests[0]["messages"][0]["content"]
    assert "ASK_FIRST" in c.ai.requests[-1]["messages"][-1]["content"]
    assert c.get("/cart")["items"] == []
    c.say("sure, butter chicken", add, {"tools": [("preview_order", {})]})  # agreed, so now it works
    assert c.of("preview")


def test_unknown_restaurant_is_not_replaced(new_chat):
    """Eval failure, intent 6: Spice House 7 does not exist, and the model quietly used Chaat House 49."""
    c = new_chat()
    c.say("order from Spice House 7", {"tools": [("search_restaurants", {"query": "Spice House 7"})]},
          {"tools": [("add_to_cart", {"dish_id": "D0001"})]}, {"text": "There is no Spice House 7 here."})
    assert "is called Spice House 7" in c.ai.requests[-1]["messages"][-1]["content"]
    assert c.get("/cart")["items"] == []


def test_refusals_reach_the_model(new_chat, sql):
    peanut = sql("SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE r.city = 'Bengaluru'"
                 " AND r.is_open AND 'peanut' = ANY(d.allergens) LIMIT 1")[0]["id"]
    c = new_chat(allergens=["peanuts"])
    c.say("something crunchy", {"tools": [("add_to_cart", {"dish_id": peanut})]}, {"text": "That has peanuts."})
    assert not c.of("tool_end")[0]["ok"]
    assert "UNSAFE_DISH" in c.ai.requests[-1]["messages"][-1]["content"]
    assert c.get("/cart")["items"] == []


def test_model_sees_profile_cart_and_past_orders(new_chat):
    c = new_chat(diet="veg", allergens=["peanuts"], budget=400)
    c.say("dosa", ADD_AND_PREVIEW)
    c.say("yes")
    c.say("my usual?", {"text": "Mysore Masala Dosa again?"})
    system = c.ai.requests[-1]["messages"][0]["content"]
    assert "Seafood" not in system and "Cuisines in Bengaluru right now: Chinese, Desserts, North Indian, South Indian, Street Food" in system
    for fact in ("diet veg", "allergies peanut", "₹400", "CART: empty", "Chaat Hub 1: 1 x Mysore Masala Dosa"):
        assert fact in system


# ---------- Replacing a dish. D0001 is a ₹343 dosa; the others are from the same restaurant. ----------

@pytest.mark.parametrize("text,expected", [
    ("swap the paneer for something less spicy", "keep"), ("replace it with a less spicy one", "keep"), ("the dal instead", "keep"),
    ("change the dosa to idli", "keep"), ("swap it for something under 300", "keep"), ("swap for one that arrives in 30 minutes", "keep"),
    ("dosa ki jagah idli kar do", "keep"), ("swap the paneer for 3 dal makhani", "free"), ("replace it with just one idli", "free"),
    ("swap one of the dosas for idli", "free"), ("swap the dosa for a single idli", "free"), ("dosa ki jagah teen idli", "free"),
    ("dosa ki jagah ek idli de do", "free"), ("dosa badal do, kuch halka de do", "keep"), ("make it two", None), ("add an idli", None), ("remove the dosa instead", None),
    ("remove the dosa and add idli", None), ("my usual instead", None)])
def test_swap_intent(text, expected):
    assert swap_intent(text, {}) == expected


def _others(sql):
    """Ids of three different suitable dishes at R001, cheapest first, and one with peanuts."""
    rows = sql("SELECT DISTINCT ON (split_part(name, ' (', 1)) id, price, allergens FROM dishes WHERE restaurant_id = 'R001'"
               " AND veg_type = 'veg' AND NOT name LIKE 'Mysore%%' ORDER BY split_part(name, ' (', 1), price, id")
    safe = sorted((r["price"], r["id"]) for r in rows if "peanut" not in r["allergens"])
    return [i for _, i in safe[:3]], next(r["id"] for r in rows if "peanut" in r["allergens"])


def _set(dish, quantity, **more):
    return ("add_to_cart", {"dish_id": dish, "quantity": quantity, "mode": "set", **more})


def _quantities(c):
    return {i["dish_id"]: i["quantity"] for i in c.get("/cart")["items"]}


def _with_cart(new_chat, items, **profile):
    c = new_chat(**profile)
    for dish, quantity in items.items():
        assert httpx.post(c.url + "/api/cart/items", headers=c.headers, json={"dish_id": dish, "quantity": quantity, "mode": "set"}).status_code == 200
    return c


PREVIEW = ("preview_order", {})
SWAP = "swap the dosa for something less spicy"


@pytest.mark.parametrize("before", [1, 2, 5])
@pytest.mark.parametrize("model_sends", [1, 2, 7])
@pytest.mark.parametrize("new_dish_first", [False, True])
def test_swap_keeps_the_quantity(new_chat, sql, before, model_sends, new_dish_first):
    """Final check: after "make it two", a swap left one dish in 1 of 5 live tries."""
    (new, *_), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": before})
    steps = [_set("D0001", 0), _set(new, model_sends)]
    c.say(SWAP, {"tools": [*(reversed(steps) if new_dish_first else steps), PREVIEW]})
    assert _quantities(c) == {new: before}
    assert [i["quantity"] for i in c.of("preview")[0]["preview"]["items"]] == [before]
    assert c.get("/orders") == []


def test_swap_with_mode_add_and_no_quantity(new_chat, sql):
    (new, *_), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": 2})
    c.say(SWAP, {"tools": [_set("D0001", 0)]}, {"tools": [("add_to_cart", {"dish_id": new})]}, {"tools": [PREVIEW]})
    assert _quantities(c) == {new: 2}


def test_swap_leaves_the_other_items_alone(new_chat, sql):
    (new, idli, vada), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": 2, idli: 3, vada: 1})
    c.say(SWAP, {"tools": [_set("D0001", 0), _set(new, 1), PREVIEW]})
    assert _quantities(c) == {new: 2, idli: 3, vada: 1}


def test_swap_into_a_dish_that_is_already_there_adds_up(new_chat, sql):
    (other, *_), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": 2, other: 3})
    c.say("swap the dosa for more of the other", {"tools": [_set("D0001", 0), ("add_to_cart", {"dish_id": other}), PREVIEW]})
    assert _quantities(c) == {other: 5}


def test_swap_with_a_stated_quantity(new_chat, sql):
    (new, *_), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": 2})
    c.say("swap the dosa for 3 of the other", {"tools": [_set("D0001", 0), _set(new, 3), PREVIEW]})
    assert _quantities(c) == {new: 3}


@pytest.mark.parametrize("new_dish_first", [False, True])
def test_unsafe_replacement_changes_nothing(new_chat, sql, new_dish_first):
    (safe, idli, _), peanut = _others(sql)
    before = {"D0001": 2, idli: 3}
    c = _with_cart(new_chat, before, allergens=["peanuts"])
    steps = [_set("D0001", 0), _set(peanut, 2)]
    c.say("swap the dosa for that one", {"tools": list(reversed(steps)) if new_dish_first else steps},
          {"tools": [_set("D0001", 0), _set(safe, 2), PREVIEW]},  # the model tries something else on its own
          {"text": "That has peanuts, so I kept your dosas."})
    assert _quantities(c) == before
    assert c.of("preview") == []
    assert "contains peanut" in json.dumps(c.ai.requests[-1]["messages"][-3:])


def test_replacement_over_the_limit_changes_nothing_until_agreed(new_chat, sql):
    (cheap, *_), _ = _others(sql)
    c = _with_cart(new_chat, {cheap: 2})
    total = c.get("/cart")["total"]
    httpx.put(c.url + "/api/cart/budget", headers=c.headers, json={"max_total": total})
    c.say("swap it for the dosa", {"tools": [_set(cheap, 0), _set("D0001", 1), PREVIEW]})
    assert _quantities(c) == {cheap: 2} and c.get("/cart")["max_total"] == total
    assert c.text.endswith("Shall I raise the limit to ₹686?")  # for two dosas, not one
    c.say("yes", {"tools": [_set(cheap, 0), _set("D0001", 1), PREVIEW]})
    assert _quantities(c) == {"D0001": 2} and c.get("/orders") == []


def test_a_cart_already_above_its_limit_is_put_back_too(new_chat, sql):
    """Found live while checking this fix: the old dish was refused as well, which emptied the cart."""
    (other, idli, _), _ = _others(sql)
    before = {"D0001": 2, idli: 1}
    c = _with_cart(new_chat, before)
    httpx.put(c.url + "/api/cart/budget", headers=c.headers, json={"max_total": 300})
    c.say(SWAP, {"tools": [_set("D0001", 0), _set(other, 2), PREVIEW]})
    assert _quantities(c) == before and c.get("/cart")["max_total"] == 300
    assert "I haven't changed your cart" in c.text
    assert {i["dish_id"]: i["quantity"] for i in c.of("cart")[-1]["cart"]["items"]} == before


def test_dish_from_another_restaurant_changes_nothing(new_chat, sql):
    (idli, *_), _ = _others(sql)
    before = {"D0001": 2, idli: 1}
    c = _with_cart(new_chat, before)
    c.say("swap the dosa for pani puri", {"tools": [_set("D0001", 0), _set("D2707", 2), PREVIEW]}, {"text": "Another restaurant."})
    assert _quantities(c) == before and c.of("preview") == []


@pytest.mark.parametrize("ending", [{"text": "What would you like?"}, {"tools": [PREVIEW]}])
def test_a_removed_dish_without_a_replacement_comes_back(new_chat, ending):
    c = _with_cart(new_chat, {"D0001": 2})
    c.say(SWAP, {"tools": [_set("D0001", 0)]}, ending, {"text": "Nothing milder here."})
    assert _quantities(c) == {"D0001": 2} and c.of("preview") == []


def test_wrong_id_may_be_corrected(new_chat, sql):
    (new, *_), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": 2})
    c.say(SWAP, {"tools": [_set("D0001", 0), _set("D9999", 1)]}, {"tools": [_set(new, 1), PREVIEW]})
    assert _quantities(c) == {new: 2}


def test_two_swaps_in_one_message(new_chat, sql):
    (a, b, c2), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": 4, a: 2})
    c.say("swap both dishes", {"tools": [_set("D0001", 0), _set(b, 4), _set(a, 0), _set(c2, 2), PREVIEW]})
    assert _quantities(c) == {b: 4, c2: 2}


def test_swap_with_an_empty_cart_changes_nothing(new_chat, sql):
    (new, *_), _ = _others(sql)
    c = new_chat()
    c.say("swap it for an idli", {"tools": [_set(new, 1), PREVIEW]})
    assert _quantities(c) == {new: 1}  # there was nothing to replace, so the usual rules apply


def test_removing_and_adding_is_not_a_swap(new_chat, sql):
    (new, *_), _ = _others(sql)
    c = _with_cart(new_chat, {"D0001": 5})
    c.say("remove the dosas and add an idli", {"tools": [_set("D0001", 0), _set(new, 1), PREVIEW]})
    assert _quantities(c) == {new: 1}


# ---------- When the AI misbehaves or is away. These pause the fake models, so they stay last. ----------

def test_internal_notes_are_never_shown(new_chat):
    """Eval run 6, intent 3: the model printed its reasoning before the answer."""
    c = new_chat()
    c.say("prawn curry", {"text": "The user |wants prawn |curry. Looking at |CANNOT BE ORDERED"}, {"text": "Prawn curry |is not safe |for you, because of your allergy."})
    assert c.text == "Prawn curry is not safe for you, because of your allergy."
    assert len(c.ai.requests) == 2
    c.say("tell me more", {"text": "A long reply that is well over |the held-back opening |still arrives |in pieces."})
    assert len(c.of("text")) > 1  # streaming still works
    c.say("hi", {"text": "Hello!"})
    assert c.text == "Hello!"  # short replies still arrive


def test_falls_back_to_the_next_model(new_chat, server):
    c = new_chat()
    c.say("hi", {"status": 503}, {"status": 503}, {"tools": [("view_cart", {})]}, {"text": "Hello!"})
    assert [r["path"].split("/")[1] for r in c.ai.requests] == ["gemini", "gemini", "groq", "groq"]
    sent = json.dumps(c.ai.requests[-1]["messages"])
    assert "extra_content" not in sent  # Groq rejects Gemini's field
    assert c.of("done")[0]["models"] == ["groq/q-one"] and c.text == "Hello!"
    status = httpx.get(server + "/api/genie/status", headers=c.headers)
    assert "503" in status.text and '"g"' not in status.text


def test_all_models_down_is_a_polite_message_and_yes_still_works(new_chat):
    import time
    time.sleep(10.5)  # let the previous test's paused models recover
    c = new_chat()
    c.say("dosa", ADD_AND_PREVIEW)
    c.say("yes", *[{"status": 503}] * 3)
    assert len(c.get("/orders")) == 1  # needs no AI at all
    c.say("more", *[{"status": 404}] * 3)
    assert "can't reach my AI model" in c.text


def test_history_privacy_and_input_checks(new_chat, server, sql):
    c = new_chat()
    c.say("yes")  # models are paused here; any reply will do
    assert [m["role"] for m in c.get(f"/chat/{c.session}")] == ["user", "assistant"]
    other = new_chat()
    assert other.get(f"/chat/{c.session}") == []
    post = lambda body, headers=c.headers: httpx.post(server + "/api/chat", headers=headers, json=body).status_code
    assert post({"session_id": c.session, "message": ""}) == 422
    assert post({"session_id": "nope", "message": "hi"}) == 422
    assert post({"session_id": c.session, "message": "hi"}, {}) == 401


def test_order_events_push_status_changes(server, new_user, sql):
    from test_orders import order_for
    user = new_user()
    order = order_for(user)["order_id"]
    rewind(sql, order, 60)
    r = httpx.get(f"{server}/api/orders/{order}/events", headers=user.headers)
    assert r.headers["content-type"].startswith("text/event-stream")
    assert json.loads(r.text.split("data: ")[1])["order"]["status"] == "DELIVERED"
    assert httpx.get(f"{server}/api/orders/{order}/events", headers=new_user().headers).status_code == 404
