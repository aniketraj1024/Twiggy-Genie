import { useEffect, useState } from "react";
import { api, toUser } from "./api.js";
import { delivery, priceLevel } from "./Browse.jsx";
import FoodImage, { PhotoCredits } from "./FoodImage.jsx";

const DIET = { veg: "Veg", egg: "Contains egg", nonveg: "Non-veg" };
const readable = (allergens) => allergens.join(", ").replaceAll("_", " ");

// The complete menu of one restaurant. It changes the same cart that Genie uses.
export default function Menu({ restaurantId, cart, onCart, onBack }) {
  const [menu, setMenu] = useState(null);
  const [error, setError] = useState(null); // { dish, message }: shown next to the dish it is about
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api("GET", `/browse/restaurants/${restaurantId}`).then(setMenu, (e) => setError({ message: e.message }));
  }, [restaurantId]);

  async function setQuantity(dish, quantity) {
    setBusy(true);
    setError(null);
    try {
      onCart(await api("POST", "/cart/items", { dish_id: dish.dish_id, quantity, mode: "set" }));
    } catch (e) {
      setError({ dish: dish.dish_id, message: e.message });
    }
    setBusy(false);
  }

  const inCart = (dish) => cart?.items.find((i) => i.dish_id === dish.dish_id)?.quantity ?? 0;
  const restaurant = menu?.restaurant;
  // Dishes the user can order come first. The rest stay visible, with the reason.
  const dishes = menu ? [...menu.dishes.filter((d) => !d.blocked_reason), ...menu.dishes.filter((d) => d.blocked_reason)] : [];

  return (
    <main className="panel page">
      <button className="link" onClick={onBack}>← All restaurants</button>
      {error && !error.dish && <p className="error" role="alert">{error.message}</p>}
      {!menu && !error && <p className="muted">Loading the menu…</p>}
      {menu && (
        <>
          <div>
            <h2>{restaurant.name}</h2>
            <p className="muted">{restaurant.cuisine} · {priceLevel(restaurant.price_band)} · ★ {restaurant.rating} · {delivery(restaurant)}</p>
          </div>
          {!restaurant.is_open && <p className="warning">This restaurant is closed, so it can't take orders now.</p>}
          <ul className="dishes">
            {dishes.map((dish) => {
              const quantity = inCart(dish);
              const blocked = Boolean(dish.blocked_reason);
              return (
                <li key={dish.dish_id} className={blocked ? "blocked" : ""} aria-label={dish.name}>
                  <FoodImage name={dish.name} size={84} />
                  <div>
                    <span className={`dot ${dish.veg_type}`} aria-hidden="true" /> <strong>{dish.name}</strong> <span>₹{dish.price}</span>
                    <p className="muted">
                      {DIET[dish.veg_type]}{dish.jain_friendly && " · Jain-friendly"} · Spice {dish.spice_level}/5 · {dish.prep_minutes} min to cook · ★ {dish.rating}
                    </p>
                    <p className="muted">{dish.allergens.length ? `Contains ${readable(dish.allergens)}` : "No labelled allergens"}</p>
                    {blocked && <p className="reason">Not for you: {toUser(dish.blocked_reason)}.</p>}
                    {error?.dish === dish.dish_id && <p className="error" role="alert">{error.message}</p>}
                  </div>
                  {/* Removing stays possible, even if the dish became unsuitable after it was added */}
                  {quantity > 0 ? (
                    <span className="qty">
                      <button aria-label={`One less ${dish.name}`} disabled={busy} onClick={() => setQuantity(dish, quantity - 1)}>−</button>
                      {quantity}
                      <button aria-label={`One more ${dish.name}`} disabled={busy || blocked || !restaurant.is_open} onClick={() => setQuantity(dish, quantity + 1)}>+</button>
                    </span>
                  ) : (
                    <button aria-label={`Add ${dish.name}`} disabled={busy || blocked || !restaurant.is_open} onClick={() => setQuantity(dish, 1)}>Add</button>
                  )}
                </li>
              );
            })}
          </ul>
          <PhotoCredits />
        </>
      )}
    </main>
  );
}
