import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import CartPanel from "./CartPanel.jsx";

const cartOf = (quantity, extra) => ({
  restaurant_name: "Chaat Hub", total: 343 * quantity, eta_minutes: 38, max_total: null, problems: [], warnings: [],
  items: [{ dish_id: "D1", name: "Dosa", unit_price: 343, quantity, line_total: 343 * quantity, veg_type: "veg" }], ...extra,
});
const PREVIEW = { confirmation_id: "cnf_1", total: 2058, address: "12 MG Road", eta_minutes: 38, warnings: ["Above the usual budget."], items: [] };
const LARGE = { code: "SECOND_CONFIRMATION_REQUIRED", message: "Ask again", second_confirmation_id: "cn2_1", total: 2058 };

let replies, sent;
beforeEach(() => {
  sent = [];
  vi.stubGlobal("localStorage", { getItem: () => "token" });
  vi.stubGlobal("fetch", vi.fn(async (path, options) => {
    sent.push([path, JSON.parse(options.body)]);
    const [status, body] = replies.shift();
    return Response.json(body, { status });
  }));
});
afterEach(cleanup);
const click = async (name) => userEvent.click(await screen.findByRole("button", { name }));

test("nothing is ordered until the review is confirmed", async () => {
  replies = [[200, PREVIEW], [201, { order_id: "O1" }]];
  const onPlaced = vi.fn();
  render(<CartPanel cart={cartOf(1)} orders={[]} onPlaced={onPlaced} />);
  expect(screen.queryByText("Place order")).toBeNull();
  await click("Review order");
  await screen.findByText(/12 MG Road/);
  expect(sent.map(([path]) => path)).toEqual(["/api/orders/preview"]);
  await click("Place order");
  expect(sent[1]).toEqual(["/api/orders", { confirmation_id: "cnf_1", second_confirmation_id: null }]);
  expect(onPlaced).toHaveBeenCalledWith({ order_id: "O1" });
});

test("above 2,000 it asks again and sends the id from the server's refusal", async () => {
  replies = [[200, PREVIEW], [409, LARGE], [201, { order_id: "O1" }]];
  const onPlaced = vi.fn();
  render(<CartPanel cart={cartOf(6)} orders={[]} onPlaced={onPlaced} />);
  await click("Review order");
  await click("Place order");
  expect((await screen.findByRole("alert")).textContent).toContain("really want");
  expect(onPlaced).not.toHaveBeenCalled();
  await click(/Yes, I'm sure/);
  expect(sent[2][1].second_confirmation_id).toBe("cn2_1");
  expect(onPlaced).toHaveBeenCalledOnce();
});

test("changing the cart throws the old review away", async () => {
  replies = [[200, PREVIEW]];
  const { rerender } = render(<CartPanel cart={cartOf(1)} orders={[]} />);
  await click("Review order");
  await screen.findByText("Place order");
  rerender(<CartPanel cart={cartOf(2)} orders={[]} />);
  expect(screen.queryByText("Place order")).toBeNull();
  expect(screen.getByText("Review order")).toBeTruthy();
});

test("a refusal is explained and needs a new review", async () => {
  replies = [[200, PREVIEW], [409, { code: "RESTAURANT_CLOSED", message: "Chaat Hub is closed." }]];
  render(<CartPanel cart={cartOf(1)} orders={[]} />);
  await click("Review order");
  await click("Place order");
  expect((await screen.findByRole("alert")).textContent).toBe("Chaat Hub is closed.");
  expect(screen.getByText("Review order")).toBeTruthy();
});

test("Not yet goes back, and a cart with a problem cannot be reviewed", async () => {
  replies = [[200, PREVIEW]];
  const { rerender } = render(<CartPanel cart={cartOf(1)} orders={[]} />);
  await click("Review order");
  await click("Not yet");
  expect(screen.queryByText("Place order")).toBeNull();
  rerender(<CartPanel cart={cartOf(1, { problems: [{ code: "UNSAFE_DISH", message: "Contains soy." }] })} orders={[]} />);
  expect(screen.getByText("Review order").disabled).toBe(true);
});
