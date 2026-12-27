import { useState } from "react";
import { api, toUser } from "./api.js";
import Checkout from "./Checkout.jsx";
import { isActive, LABELS } from "./Orders.jsx";

export default function CartPanel({ open, cart, onCart, orders, onViewOrders, onPlaced }) {
  const [error, setError] = useState("");

  async function change(request) {
    setError("");
    try {
      onCart(await request());
    } catch (e) {
      setError(e.message);
    }
  }
  const active = orders.filter(isActive);
  const setQuantity = (item, quantity) =>
    change(() => api("POST", "/cart/items", { dish_id: item.dish_id, quantity, mode: "set" }));

  return (
    <aside className={`panel cart ${open ? "open" : ""}`} aria-label="Cart">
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
          <Checkout key={cart.items.map((i) => `${i.dish_id}x${i.quantity}`).join()} cart={cart} onPlaced={onPlaced} />
          <button className="link" onClick={() => change(() => api("DELETE", "/cart"))}>Empty cart</button>
        </>
      )}
      {error && <p className="error" role="alert">{error}</p>}
      {active.length > 0 && (
        <p className="on-the-way" aria-live="polite">
          {active.length === 1
            ? `1 order on the way: ${LABELS[active[0].status]}, about ${active[0].minutes_left} min left.`
            : `${active.length} orders on the way.`}{" "}
          <button className="link" onClick={onViewOrders}>View</button>
        </p>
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
