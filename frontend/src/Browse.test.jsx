import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import Browse, { delivery, matches, typicalPrice } from "./Browse.jsx";
import CartPanel from "./CartPanel.jsx";

const place = (id, name, extra) => ({
  restaurant_id: id, name, city: "Pune", cuisine: "Chinese", rating: 4, is_open: true, open_hours: "10:00-23:00",
  distance_km: 3, typical_price: 286, has_jain: false, dishes_for_you: 5, eta_minutes: 25, ...extra,
});
const PLACES = [
  place("R1", "Dragon Hub", {}),
  place("R2", "Tadka Co", { cuisine: "North Indian", rating: 4.6, typical_price: 341, has_jain: true, eta_minutes: 19 }),
  place("R3", "Sweet Kitchen", { cuisine: "Desserts", rating: 3.4, typical_price: 126, is_open: false, eta_minutes: null }),
];
const dish = (id, name, extra) => ({
  dish_id: id, name, price: 200, veg_type: "veg", jain_friendly: true, spice_level: 3, allergens: [], rating: 4,
  prep_minutes: 10, eta_minutes: 25, blocked_reason: null, ...extra,
});
const DISHES = [
  dish("D2", "Vada Pav", { allergens: ["gluten", "tree_nut"], jain_friendly: false, blocked_reason: "'Vada Pav' contains gluten, which the user is allergic to" }),
  dish("D1", "Jeera Rice"),
];
const cartOf = (quantity) => ({
  restaurant_name: "Tadka Co", total: 200 * quantity, eta_minutes: 25, max_total: null, problems: [], warnings: [],
  items: quantity ? [{ dish_id: "D1", name: "Jeera Rice", unit_price: 200, quantity, line_total: 200 * quantity, veg_type: "veg" }] : [],
});

let sent, refusal;
beforeEach(() => {
  [sent, refusal] = [[], null];
  vi.stubGlobal("localStorage", { getItem: () => "token" });
  vi.stubGlobal("fetch", vi.fn(async (path, options) => {
    const body = options.body && JSON.parse(options.body);
    sent.push([options.method, path, body]);
    if (path === "/api/browse/restaurants") return Response.json(PLACES);
    if (path.startsWith("/api/browse/restaurants/")) {
      return Response.json({ restaurant: PLACES.find((p) => path.endsWith(p.restaurant_id)), dishes: DISHES });
    }
    return refusal ? Response.json(refusal, { status: 409 }) : Response.json(cartOf(body.quantity ?? 0));
  }));
});
afterEach(cleanup);

// The same arrangement as in App: one cart, given to both Browse and the cart panel
function Page() {
  const [cart, setCart] = useState(cartOf(0));
  return (
    <>
      <Browse profile={{ city: "Pune" }} cart={cart} onCart={setCart} />
      <CartPanel cart={cart} onCart={setCart} orders={[]} />
      <button onClick={() => setCart(cartOf(4))}>Genie changes the cart</button>
    </>
  );
}
const names = () => within(document.querySelector(".cards")).queryAllByRole("button").map((b) => b.querySelector("strong").textContent);
async function openMenu(name) {
  const user = userEvent.setup();
  render(<Page />);
  await user.click(await screen.findByRole("button", { name: new RegExp(name) }));
  await screen.findByRole("heading", { name });
  return user;
}

test("each filter works, and they combine", () => {
  const all = { text: "", cuisine: "", rating: 0, price: 0, jain: false, open: false };
  const found = (change) => PLACES.filter((p) => matches(p, { ...all, ...change })).map((p) => p.restaurant_id);
  expect(found({})).toEqual(["R1", "R2", "R3"]);
  expect(found({ text: " dragon " })).toEqual(["R1"]);
  expect(found({ text: "indian" })).toEqual(["R2"]); // cuisine counts too
  expect(found({ cuisine: "Desserts" })).toEqual(["R3"]);
  expect(found({ rating: 4 })).toEqual(["R1", "R2"]);
  expect(found({ price: 150 })).toEqual(["R3"]);
  expect(found({ price: 250 })).toEqual(["R3"]);
  expect(found({ price: 350 })).toEqual(["R1", "R2", "R3"]);
  expect(found({ price: 286 })).toEqual(["R3"]); // "under" means below, not equal
  expect(found({ jain: true })).toEqual(["R2"]);
  expect(found({ open: true, price: 300 })).toEqual(["R1"]);
});

test("a restaurant without dishes is labelled, and no price filter matches it", () => {
  const empty = place("R5", "New Place", { typical_price: null, dishes_for_you: 0, eta_minutes: null });
  expect(typicalPrice(empty)).toBe("No dishes yet");
  expect(typicalPrice(PLACES[0])).toBe("Typical dish price: ₹286");
  const all = { text: "", cuisine: "", rating: 0, price: 0, jain: false, open: false };
  expect(matches(empty, all)).toBe(true);
  expect(matches(empty, { ...all, price: 500 })).toBeFalsy();
});

test("a closed restaurant says Closed instead of a time", () => {
  expect(delivery(PLACES[1])).toBe("From 19 min");
  expect(delivery(PLACES[2])).toBe("Closed");
  expect(delivery(place("R4", "X", { eta_minutes: null }))).toBe("Nothing here fits your profile");
});

test("searching narrows the list, and clearing brings it back", async () => {
  const user = userEvent.setup();
  render(<Page />);
  await waitFor(() => expect(names()).toEqual(["Dragon Hub", "Tadka Co", "Sweet Kitchen"]));
  await user.type(screen.getByLabelText("Search"), "tadka");
  expect(names()).toEqual(["Tadka Co"]);
  await user.type(screen.getByLabelText("Search"), "zzz");
  expect(names()).toEqual([]);
  await user.click(screen.getByText("Clear filters"));
  expect(names()).toHaveLength(3);
});

test("an unsafe dish is visible, explained, and cannot be added", async () => {
  await openMenu("Tadka Co");
  const row = screen.getByRole("listitem", { name: "Vada Pav" });
  expect(row.textContent).toContain("Contains gluten, tree nut");
  expect(row.textContent).toContain("which you are allergic to"); // reworded for the person
  expect(screen.getByRole("button", { name: "Add Vada Pav" }).disabled).toBe(true);
  expect(screen.getByRole("button", { name: "Add Jeera Rice" }).disabled).toBe(false);
});

test("nothing can be added at a closed restaurant", async () => {
  await openMenu("Sweet Kitchen");
  expect(screen.getByRole("button", { name: "Add Jeera Rice" }).disabled).toBe(true);
  expect(screen.getByText(/closed, so it can't take orders/)).toBeTruthy();
});

test("the menu, the cart panel and Genie all show the same cart", async () => {
  const user = await openMenu("Tadka Co");
  const quantity = () => screen.getByRole("listitem", { name: "Jeera Rice" }).querySelector(".qty")?.textContent;
  await user.click(screen.getByRole("button", { name: "Add Jeera Rice" }));
  expect(sent.at(-1)).toEqual(["POST", "/api/cart/items", { dish_id: "D1", quantity: 1, mode: "set" }]); // the existing cart API
  await waitFor(() => expect(quantity()).toBe("−1+"));
  expect(document.querySelector(".cart .total").textContent).toBe("Total₹200");
  await user.click(within(document.querySelector(".dishes")).getByRole("button", { name: "One more Jeera Rice" }));
  await waitFor(() => expect(document.querySelector(".cart .total").textContent).toBe("Total₹400"));
  await user.click(screen.getByText("Genie changes the cart"));
  expect(quantity()).toBe("−4+");
});

test("a limit left on an empty cart is visible and can be removed", async () => {
  const onCart = vi.fn();
  render(<CartPanel cart={{ ...cartOf(0), max_total: 300 }} onCart={onCart} orders={[]} />);
  expect(document.querySelector(".cart").textContent).toContain("Limit for this order: ₹300");
  refusal = null;
  await userEvent.click(screen.getByText("Remove limit"));
  expect(sent.at(-1)).toEqual(["PUT", "/api/cart/budget", { max_total: null }]);
});

test("a refusal from the server is shown beside the dish", async () => {
  const user = await openMenu("Tadka Co");
  refusal = { code: "DIFFERENT_RESTAURANT", message: "The cart already has items from Dragon Hub." };
  await user.click(screen.getByRole("button", { name: "Add Jeera Rice" }));
  const alert = await within(screen.getByRole("listitem", { name: "Jeera Rice" })).findByRole("alert");
  expect(alert.textContent).toContain("Dragon Hub");
});
