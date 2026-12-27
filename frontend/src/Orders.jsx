import { useEffect, useState } from "react";
import { api, stream } from "./api.js";
import { FoodStack } from "./FoodImage.jsx";

const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
export const LABELS = {
  PLACED: "Placed", ACCEPTED: "Accepted", PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "On the way", DELIVERED: "Delivered", CANCELLED: "Cancelled",
};
export const isActive = (order) => !["DELIVERED", "CANCELLED"].includes(order.status);

// Shows nothing. While an order is on its way, the server pushes each change to us.
// App renders one per active order, so tracking continues on every tab.
export function OrderTracker({ orderId, onOrder }) {
  useEffect(() => {
    const stop = new AbortController();
    stream("GET", `/orders/${orderId}/events`, undefined, (e) => onOrder(e.order), stop.signal).catch(() => {});
    return () => stop.abort();
  }, [orderId, onOrder]);
  return null;
}

export default function Orders({ orders, onOrder, onStart }) {
  const active = orders.filter(isActive);
  const past = orders.filter((o) => !isActive(o));
  return (
    <main className="panel page">
      <h2>Active orders</h2>
      {active.length ? active.map((o) => <OrderCard key={o.order_id} order={o} onOrder={onOrder} />) : (
        <p className="muted">Nothing on the way. <button className="link" onClick={onStart}>Ask Genie for something</button></p>
      )}
      <h2>Order history</h2>
      {past.length ? past.map((o) => <OrderCard key={o.order_id} order={o} onOrder={onOrder} />) : (
        <p className="muted">Delivered and cancelled orders will appear here.</p>
      )}
    </main>
  );
}

function OrderCard({ order, onOrder }) {
  const [error, setError] = useState("");
  const step = STAGES.indexOf(order.status);
  const placed = new Date(order.history[0].at)
    .toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
  return (
    <article className="order" aria-label={`${LABELS[order.status]} order from ${order.restaurant_name}`}>
      <p><strong>{order.restaurant_name}</strong><span>₹{order.total}</span></p>
      <div className="order-items">
        <FoodStack items={order.items} size={40} />
        <span className="muted">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</span>
      </div>
      {isActive(order) && (
        <div className="steps" role="img" aria-label={`Step ${step + 1} of 5: ${LABELS[order.status]}`}>
          {STAGES.map((s, i) => <span key={s} className={i <= step ? "on" : ""} />)}
        </div>
      )}
      <p>
        <span aria-live="polite">{LABELS[order.status]}{isActive(order) && ` · about ${order.minutes_left} min left`}</span>
        {order.can_cancel ? (
          <button className="link" onClick={() => api("POST", `/orders/${order.order_id}/cancel`).then(onOrder, (e) => setError(e.message))}>
            Cancel
          </button>
        ) : <span className="muted">{placed}</span>}
      </p>
      {error && <p className="error" role="alert">{error}</p>}
    </article>
  );
}
