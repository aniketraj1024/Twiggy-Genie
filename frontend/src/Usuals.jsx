import { useEffect, useState } from "react";
import { api, toUser } from "./api.js";
import { FoodStack } from "./FoodImage.jsx";

const day = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

export function habit(combination) {
  if (combination.times_ordered === 1) return "Ordered once";
  return `${combination.is_usual ? "Your usual, ordered" : "Ordered"} ${combination.times_ordered} times`;
}

// The strongest combinations from the user's own delivered orders. "Try again" only fills the
// shared cart, through the normal cart API: ordering still needs a preview and a yes.
export default function Usuals({ refresh, onCart, onAdded }) {
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null); // { key, message, failed }

  useEffect(() => {
    api("GET", "/usuals").then(setHistory, () => {}); // a missing section is better than an error here
  }, [refresh]);

  // Every combination marked as usual; for a restaurant without one, its strongest
  const cards = history.flatMap((h) => {
    const usual = h.combinations.filter((c) => c.is_usual);
    return (usual.length ? usual : h.combinations.slice(0, 1)).map((c) => ({ ...c, place: h.restaurant_name }));
  }).slice(0, 3);
  if (!cards.length) return null;

  async function tryAgain(card, key) {
    setBusy(true);
    setResult(null);
    try {
      for (const item of card.items) { // "set" makes a double click harmless
        onCart(await api("POST", "/cart/items", { dish_id: item.dish_id, quantity: item.quantity, mode: "set" }));
      }
      setResult({ key, message: "Added to your cart. Nothing is ordered yet." });
      onAdded?.();
    } catch (e) {
      setResult({ key, message: e.message, failed: true });
    }
    setBusy(false);
  }

  return (
    <section className="usuals" aria-label="Your usual orders">
      <h3>Your usual orders</h3>
      <ul className="cards">
        {cards.map((card) => {
          const key = card.place + card.items.map((i) => i.dish_id + i.quantity).join();
          return (
            <li key={key} className="card">
              <FoodStack items={card.items} size={56} />
              <strong>{card.place}</strong>
              <span>{card.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</span>
              <span className="muted">{habit(card)} · last on {day(card.last_ordered)}</span>
              {card.problems.length > 0
                ? card.problems.map((p) => <span key={p} className="reason">Not possible now: {toUser(p)}</span>)
                : <span>₹{card.current_total} today · about {card.eta_minutes} min</span>}
              <button className="again" disabled={busy || card.problems.length > 0} onClick={() => tryAgain(card, key)}
                aria-label={`Try again: ${card.place}`}>Try again</button>
              {result?.key === key && <span className={result.failed ? "error" : ""} role={result.failed ? "alert" : "status"}>{result.message}</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
