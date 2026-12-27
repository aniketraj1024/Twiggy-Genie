import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import Usuals from "./Usuals.jsx";

const combination = (extra) => ({
  items: [{ dish_id: "D1", name: "Dosa", quantity: 2, current_price: 100 }, { dish_id: "D2", name: "Idli", quantity: 1, current_price: 50 }],
  times_ordered: 3, last_ordered: "2026-12-20T10:00:00Z", usual_meal: "dinner", is_usual: true, is_last_order: true,
  current_total: 250, eta_minutes: 30, problems: [], ...extra,
});
const place = (name, ...combinations) => ({ restaurant_id: name, restaurant_name: name, order_count: 3, combinations, favourite_dishes: [] });

let history, sent, refuse;
beforeEach(() => {
  [sent, refuse] = [[], null];
  vi.stubGlobal("localStorage", { getItem: () => "token" });
  vi.stubGlobal("fetch", vi.fn(async (path, options) => {
    if (path === "/api/usuals") return Response.json(history);
    sent.push([options.method, path, JSON.parse(options.body)]);
    return refuse ? Response.json(refuse, { status: 409 }) : Response.json({ items: [], total: sent.length });
  }));
});
afterEach(cleanup);
const again = (name) => screen.findByRole("button", { name: `Try again: ${name}` });

test("shows what, how often, when, and today's price", async () => {
  history = [place("Chaat Hub", combination())];
  render(<Usuals onCart={() => {}} />);
  await again("Chaat Hub");
  const card = screen.getByRole("listitem").textContent;
  for (const part of ["2 × Dosa, 1 × Idli", "Your usual, ordered 3 times", "20 Dec", "₹250 today", "about 30 min"]) expect(card).toContain(part);
});

test("Try again fills the shared cart through the normal API, and orders nothing", async () => {
  history = [place("Chaat Hub", combination())];
  const [onCart, onAdded] = [vi.fn(), vi.fn()];
  render(<Usuals onCart={onCart} onAdded={onAdded} />);
  await userEvent.click(await again("Chaat Hub"));
  await screen.findByText(/Nothing is ordered yet/);
  expect(sent).toEqual([
    ["POST", "/api/cart/items", { dish_id: "D1", quantity: 2, mode: "set" }],
    ["POST", "/api/cart/items", { dish_id: "D2", quantity: 1, mode: "set" }],
  ]);
  expect(onCart).toHaveBeenCalledTimes(2);
  expect(onAdded).toHaveBeenCalledOnce();
});

test("an order that isn't possible today is explained and disabled", async () => {
  history = [place("Chaat Hub", combination({ problems: ["'Dosa' contains soy, which the user is allergic to."] }))];
  render(<Usuals onCart={() => {}} />);
  expect((await again("Chaat Hub")).disabled).toBe(true);
  expect(screen.getByText(/which you are allergic to/)).toBeTruthy();
});

test("a refusal is shown, and nothing more is added", async () => {
  history = [place("Chaat Hub", combination())];
  refuse = { code: "DIFFERENT_RESTAURANT", message: "The cart already has items from Tadka Co." };
  const onAdded = vi.fn();
  render(<Usuals onCart={() => {}} onAdded={onAdded} />);
  await userEvent.click(await again("Chaat Hub"));
  expect((await screen.findByRole("alert")).textContent).toContain("Tadka Co");
  expect(sent).toHaveLength(1);
  expect(onAdded).not.toHaveBeenCalled();
});

test("equal habits both appear; a single order isn't called a usual; no history shows nothing", async () => {
  history = [
    place("Tie", combination(), combination({ items: [{ dish_id: "D3", name: "Vada", quantity: 1 }] })),
    place("Once", combination({ times_ordered: 1, is_usual: false })),
  ];
  const { rerender, container } = render(<Usuals refresh="1" onCart={() => {}} />);
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(3));
  expect(screen.getByText(/Ordered once/)).toBeTruthy();
  history = [];
  rerender(<Usuals refresh="2" onCart={() => {}} />);
  await waitFor(() => expect(container.textContent).toBe(""));
});
