import { useEffect, useState } from "react";
import { api } from "./api.js";
import { PhotoCredits, RestaurantImage } from "./FoodImage.jsx";
import Menu from "./Menu.jsx";
import Usuals from "./Usuals.jsx";

const NO_FILTERS = { text: "", cuisine: "", rating: 0, price: 0, jain: false, open: false };
const PRICE_LIMITS = [150, 250, 350, 500];
export const typicalPrice = (restaurant) => (restaurant.typical_price ? `Typical dish price: ₹${restaurant.typical_price}` : "No dishes yet");

export function matches(restaurant, filters) {
  const text = filters.text.trim().toLowerCase();
  return (
    (!text || restaurant.name.toLowerCase().includes(text) || restaurant.cuisine.toLowerCase().includes(text))
    && (!filters.cuisine || restaurant.cuisine === filters.cuisine)
    && restaurant.rating >= filters.rating
    && (!filters.price || (restaurant.typical_price && restaurant.typical_price < filters.price))
    && (!filters.jain || restaurant.has_jain)
    && (!filters.open || restaurant.is_open)
  );
}

// "Closed", the fastest dish this user can order, or an honest "nothing for you"
export function delivery(restaurant) {
  if (!restaurant.is_open) return "Closed";
  return restaurant.eta_minutes ? `From ${restaurant.eta_minutes} min` : "Nothing here fits your profile";
}

export default function Browse({ profile, habitsVersion, cart, onCart }) {
  const [restaurants, setRestaurants] = useState(null);
  const [filters, setFilters] = useState(NO_FILTERS);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api("GET", "/browse/restaurants").then(setRestaurants, (e) => setError(e.message));
  }, []);

  if (selected) return <Menu restaurantId={selected} cart={cart} onCart={onCart} onBack={() => setSelected(null)} />;

  const set = (field, value) => setFilters({ ...filters, [field]: value });
  const cuisines = [...new Set((restaurants ?? []).map((r) => r.cuisine))].sort();
  const shown = (restaurants ?? []).filter((r) => matches(r, filters));

  return (
    <main className="panel page">
      <Usuals refresh={habitsVersion} onCart={onCart} />
      <h2>Restaurants in {profile.city}</h2>
      <div className="filters">
        <label>Search<input type="search" placeholder="Name or cuisine" value={filters.text} onChange={(e) => set("text", e.target.value)} /></label>
        <label>Cuisine
          <select value={filters.cuisine} onChange={(e) => set("cuisine", e.target.value)}>
            <option value="">All</option>
            {cuisines.map((c) => <option key={c}>{c}</option>)}
          </select>
        </label>
        <label>Rating
          <select value={filters.rating} onChange={(e) => set("rating", Number(e.target.value))}>
            <option value={0}>Any</option>
            {[3.5, 4, 4.5].map((r) => <option key={r} value={r}>{r} and above</option>)}
          </select>
        </label>
        <label>Typical dish price
          <select value={filters.price} onChange={(e) => set("price", Number(e.target.value))}>
            <option value={0}>Any</option>
            {PRICE_LIMITS.map((p) => <option key={p} value={p}>Under ₹{p}</option>)}
          </select>
        </label>
        <label className="check"><input type="checkbox" checked={filters.jain} onChange={(e) => set("jain", e.target.checked)} />Has Jain dishes</label>
        <label className="check"><input type="checkbox" checked={filters.open} onChange={(e) => set("open", e.target.checked)} />Open now</label>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {!restaurants && !error && <p className="muted">Loading restaurants…</p>}
      {restaurants && <p className="muted" role="status">{shown.length} of {restaurants.length} restaurants</p>}
      {restaurants && shown.length === 0 && (
        <p>No restaurant matches these filters. <button className="link" onClick={() => setFilters(NO_FILTERS)}>Clear filters</button></p>
      )}
      <ul className="cards">
        {shown.map((r) => (
          <li key={r.restaurant_id}>
            <button className={`card pictured ${r.is_open ? "" : "closed"}`} onClick={() => setSelected(r.restaurant_id)}>
              <RestaurantImage restaurant={r} size={76} />
              <span className="card-text">
              <strong>{r.name}</strong>
              <span className="muted">{r.cuisine}</span>
              <span>{typicalPrice(r)}</span>
              <span>★ {r.rating} · {delivery(r)}</span>
              <span className="muted">{r.dishes_for_you} {r.dishes_for_you === 1 ? "dish suits" : "dishes suit"} you{r.has_jain && " · Jain dishes"}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <PhotoCredits />
    </main>
  );
}
