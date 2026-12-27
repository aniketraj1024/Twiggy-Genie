import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import CartPanel from "./CartPanel.jsx";
import Orders from "./Orders.jsx";

const order = (id, status, extra) => ({
  order_id: id, status, restaurant_name: `Place ${id}`, total: 100, eta_minutes: 20, minutes_left: 12, can_cancel: false,
  items: [{ dish_id: "D1", name: "Dosa", quantity: 2 }], history: [{ status: "PLACED", at: "2026-12-27T08:00:00Z" }], ...extra,
});
const EMPTY = { items: [], total: 0, max_total: null, problems: [], warnings: [] };
const ALL = [order("1", "PREPARING", { can_cancel: true }), order("2", "DELIVERED"), order("3", "CANCELLED")];

let reply;
beforeEach(() => {
  vi.stubGlobal("localStorage", { getItem: () => "token" });
  vi.stubGlobal("fetch", vi.fn(async () => reply));
});
afterEach(cleanup);

test("active orders are apart from the history", () => {
  render(<Orders orders={ALL} onOrder={() => {}} />);
  const page = document.querySelector("main").textContent;
  const [active, history] = page.split("Order history");
  expect(active).toContain("Place 1");
  expect(active).toContain("about 12 min left");
  expect(active).not.toContain("Place 2");
  expect(history).toContain("Place 2");
  expect(history).toContain("Cancelled");
  expect(history).toContain("27 Dec");
});

test("only an order that can be cancelled offers it, and a refusal is shown", async () => {
  const onOrder = vi.fn();
  render(<Orders orders={ALL} onOrder={onOrder} />);
  expect(screen.getAllByText("Cancel")).toHaveLength(1);
  reply = Response.json({ code: "CANNOT_CANCEL", message: "It is already out for delivery." }, { status: 409 });
  await userEvent.click(screen.getByText("Cancel"));
  expect((await screen.findByRole("alert")).textContent).toContain("out for delivery");
  reply = Response.json(order("1", "CANCELLED"));
  await userEvent.click(screen.getByText("Cancel"));
  expect(onOrder).toHaveBeenCalledWith(expect.objectContaining({ status: "CANCELLED" }));
});

test("no orders yet", async () => {
  const onStart = vi.fn();
  render(<Orders orders={[]} onStart={onStart} />);
  await userEvent.click(screen.getByText("Ask Genie for something"));
  expect(onStart).toHaveBeenCalledOnce();
});

test("the cart shows only the cart, with one line about an order on the way", async () => {
  const onViewOrders = vi.fn();
  const { rerender } = render(<CartPanel cart={EMPTY} orders={ALL} onViewOrders={onViewOrders} />);
  const panel = within(screen.getByRole("complementary"));
  expect(panel.getByText(/1 order on the way: Preparing, about 12 min left/)).toBeTruthy();
  expect(panel.queryByText(/Place/)).toBeNull();
  await userEvent.click(panel.getByText("View"));
  expect(onViewOrders).toHaveBeenCalledOnce();
  rerender(<CartPanel cart={EMPTY} orders={[ALL[1]]} />);
  expect(panel.queryByText(/on the way/)).toBeNull();
});
