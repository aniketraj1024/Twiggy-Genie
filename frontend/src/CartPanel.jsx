import { useEffect, useState } from "react";
import { api, stream, toUser } from "./api.js";

const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const LABELS = {
  PLACED: "Placed", ACCEPTED: "Accepted", PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "On the way", DELIVERED: "Delivered", CANCELLED: "Cancelled",
};
const isActive = (order) => !["DELIVERED", "CANCELLED"].includes(order.status);

export default function CartPanel({ open, cart, onCart, orders, onOrder }) {
  const [error, setError] = useState("");

  async function change(request) {
    setError("");
    try {
      onCart(await request());
    } catch (e) {
      setError(e.message);
    }
  }
  const setQuantity = (item, quantity) =>
    change(() => api("POST", "/cart/items", { dish_id: item.dish_id, quantity, mode: "set" }));

  return (
    <aside className={`panel cart ${open ? "open" : ""}`} aria-label="Cart and orders">
      <h2>Your cart</h2>
      {!cart?.items.length ? (
        <>
          <p className="muted">Nothing here yet. Tell Genie what you'd like, or browse restaurants.</p>
          <Limit cart={cart} change={change} />
        </>
      ) : (
        <>
          <p className="muted">{cart.restaurant_name}</p>
          <ul className="items">
            {cart.items.map((item) => (
              <li key={item.dish_id}>
                <span className={`dot ${item.veg_type}`} title={item.veg_type} />
                <span className="name">{item.name}<small>₹{item.unit_price} each</small></span>
                <span className="qty">
                  <button aria-label={`One less ${item.name}`} onClick={() => setQuantity(item, item.quantity - 1)}>−</button>
                  {item.quantity}
                  <button aria-label={`One more ${item.name}`} onClick={() => setQuantity(item, item.quantity + 1)}>+</button>
                </span>
                <span className="price">₹{item.line_total}</span>
              </li>
            ))}
          </ul>
          <p className="total"><span>Total</span><strong>₹{cart.total}</strong></p>
          <p className="muted">
            About {cart.eta_minutes} min
          </p>
          <Limit cart={cart} change={change} />
          {cart.problems.map((p) => <p key={p.message} className="error">{toUser(p.message)}</p>)}
          {cart.warnings.map((w) => <p key={w} className="warning">{w}</p>)}
          <button className="link" onClick={() => change(() => api("DELETE", "/cart"))}>Empty cart</button>
        </>
      )}
      {error && <p className="error" role="alert">{error}</p>}
      {orders.length > 0 && (
        <>
          <h2>Your orders</h2>
          {orders.slice(0, 5).map((order) => <OrderCard key={order.order_id} order={order} onOrder={onOrder} />)}
        </>
      )}
    </aside>
  );
}

// A budget the user stated in the chat. It blocks anything dearer, so it must be easy to see and undo.
function Limit({ cart, change }) {
  if (!cart?.max_total) return null;
  return (
    <p>Limit for this order: ₹{cart.max_total}. <button className="link" onClick={() => change(() => api("PUT", "/cart/budget", { max_total: null }))}>Remove limit</button></p>
  );
}

function OrderCard({ order, onOrder }) {
  const [error, setError] = useState("");
  const active = isActive(order);

  // While the order is on its way, the server pushes each status change to us.
  useEffect(() => {
    if (!active) return undefined;
    const stop = new AbortController();
    stream("GET", `/orders/${order.order_id}/events`, undefined, (e) => onOrder(e.order), stop.signal).catch(() => {});
    return () => stop.abort();
  }, [order.order_id, active, onOrder]);

  const step = STAGES.indexOf(order.status);
  return (
    <article className="order">
      <p><strong>{order.restaurant_name}</strong><span>₹{order.total}</span></p>
      <p className="muted">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</p>
      {step >= 0 && (
        <div className="steps" role="img" aria-label={`Step ${step + 1} of 5: ${LABELS[order.status]}`}>
          {STAGES.map((s, i) => <span key={s} className={i <= step ? "on" : ""} />)}
        </div>
      )}
      <p>
        <span aria-live="polite">{LABELS[order.status]}{active && ` · about ${order.minutes_left} min left`}</span>
        {order.can_cancel && (
          <button className="link" onClick={() => api("POST", `/orders/${order.order_id}/cancel`).then(onOrder, (e) => setError(e.message))}>
            Cancel
          </button>
        )}
      </p>
      {error && <p className="error" role="alert">{error}</p>}
    </article>
  );
}
