import { useState } from "react";
import { api, toUser } from "./api.js";

// Ordering straight from the cart, through the same preview and confirmation API that Genie uses.
// CartPanel gives this a new key whenever the cart changes, so an old review never stays on screen.
export default function Checkout({ cart, onPlaced }) {
  const [preview, setPreview] = useState(null);
  const [secondId, setSecondId] = useState(null); // revealed by the server for orders above ₹2,000
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function attempt(action) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      if (e.body?.code === "SECOND_CONFIRMATION_REQUIRED") {
        setSecondId(e.body.second_confirmation_id);
      } else {
        setError(e.message);
        cancel(); // the confirmation is used up, expired or out of date: review again
      }
    }
    setBusy(false);
  }

  function cancel() {
    setPreview(null);
    setSecondId(null);
  }

  const review = () => attempt(async () => setPreview(await api("POST", "/orders/preview", {})));
  const place = () => attempt(async () => {
    onPlaced(await api("POST", "/orders", { confirmation_id: preview.confirmation_id, second_confirmation_id: secondId }));
  });

  return (
    <div className="checkout">
      {error && <p className="error" role="alert">{error}</p>}
      {!preview ? (
        <button className="primary" disabled={busy || cart.problems.length > 0} onClick={review}>Review order</button>
      ) : (
        <>
          <p>
            <strong>₹{preview.total}</strong> to {preview.address}, in about {preview.eta_minutes} min.
          </p>
          {secondId && (
            <p className="warning" role="alert">This is a large order, above ₹2,000. Do you really want to place it?</p>
          )}
          {preview.warnings.filter(() => !secondId).map((w) => <p key={w} className="warning">{toUser(w)}</p>)}
          <div className="confirm">
            <button className="primary" disabled={busy} onClick={place}>
              {secondId ? `Yes, I'm sure: ₹${preview.total}` : "Place order"}
            </button>
            <button disabled={busy} onClick={cancel}>Not yet</button>
          </div>
        </>
      )}
    </div>
  );
}
