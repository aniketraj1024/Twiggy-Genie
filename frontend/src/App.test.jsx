import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App.jsx";

const REPLIES = {
  "/api/profile": { diet: "veg", allergens: [], city: "Pune", address: "Home", default_budget: null },
  "/api/cart": { items: [], total: 0, max_total: null, problems: [], warnings: [] },
};
beforeEach(() => {
  const store = { twiggy_token: "t", twiggy_session: "s" };
  vi.stubGlobal("localStorage", { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem: (k) => { delete store[k]; } });
  vi.stubGlobal("fetch", vi.fn(async (path) => Response.json(REPLIES[path] ?? [])));
  Element.prototype.scrollIntoView = () => {};
});
afterEach(cleanup);

test("the open cart is marked, and any tab or New chat closes it", async () => {
  render(<App />);
  const cart = await screen.findByRole("button", { name: /^Cart/ });
  const app = document.querySelector(".app");
  for (const next of ["Profile", "Browse", "Orders", "Genie", "New chat"]) {
    await userEvent.click(cart);
    expect(app.classList.contains("cart-open")).toBe(true);
    expect(cart.getAttribute("aria-expanded")).toBe("true");
    await userEvent.click(screen.getByRole("button", { name: next }));
    expect(app.classList.contains("cart-open"), next).toBe(false);
  }
});
