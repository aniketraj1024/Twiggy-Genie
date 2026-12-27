import photos from "./photos.json";

// photos.json has one entry per base dish. Photos: { file, author, license, license_url, source }.
// Where no accurate, freely licensed photo was found, a drawing: { file, illustration: true }.

// "Masala Dosa (Large)" and "Masala Dosa" are the same food. Other brackets, as in "Veg Thali (Coastal)", stay.
export const baseName = (name) => name.replace(/\s*\((Regular|Large|Combo|Special)\)$/, "").replace(/\s*\(Coastal\)$/, "");

// Object.hasOwn, so that a dish called "constructor" cannot find something that isn't a photo
export const photoOf = (name, all = photos) => (Object.hasOwn(all, baseName(name)) ? all[baseName(name)] : null);

// A restaurant is shown with a typical dish of its cuisine, never with a photo of some other real restaurant.
const TYPICAL = {
  "South Indian": ["Masala Dosa", "Idli Sambar", "Medu Vada"],
  "North Indian": ["Kadai Paneer", "Dal Makhani", "Chole Bhature"],
  Chinese: ["Veg Hakka Noodles", "Veg Manchurian", "Chilli Paneer"],
  Biryani: ["Veg Dum Biryani", "Paneer Biryani", "Hyderabadi Chicken Biryani"],
  "Street Food": ["Pani Puri", "Pav Bhaji", "Vada Pav"],
  Healthy: ["Quinoa Salad", "Sprouts Chaat", "Millet Khichdi"],
  Seafood: ["Prawn Curry", "Fish Fry", "Crab Masala"],
  Desserts: ["Gulab Jamun", "Rasmalai", "Chocolate Brownie"],
};

// The same restaurant always gets the same picture
export function typicalDish(cuisine, restaurantId, all = photos) {
  const options = (TYPICAL[cuisine] ?? []).filter((d) => photoOf(d, all));
  return options.length ? options[Number(restaurantId.replace(/\D/g, "")) % options.length] : null;
}

// Fixed width and height, so nothing jumps while photos load. Without an accurate photo: a plain plate.
export default function FoodImage({ name, size, alt, all = photos }) {
  const photo = name && photoOf(name, all);
  if (!photo) {
    return (
      <svg className="food" width={size} height={size} viewBox="0 0 64 64" role="img" aria-label={alt ?? `No photo of ${baseName(name ?? "this food")}`}>
        <rect width="64" height="64" className="plate-ground" />
        <circle cx="32" cy="32" r="19" className="plate" />
        <circle cx="32" cy="32" r="12" className="plate-inner" />
      </svg>
    );
  }
  return (
    <img className="food" src={`/food/${photo.file}`} width={size} height={size} loading="lazy" decoding="async"
      alt={alt ?? `${baseName(name)} (${photo.illustration ? "illustration" : "example photo"})`} />
  );
}

export function RestaurantImage({ restaurant, size }) {
  return <FoodImage name={typicalDish(restaurant.cuisine, restaurant.restaurant_id)} size={size} alt={`Example of ${restaurant.cuisine} food`} />;
}

// Up to three different dishes, side by side
export function FoodStack({ items, size }) {
  const names = [...new Set(items.map((i) => baseName(i.name)))];
  return (
    <span className="food-stack">
      {names.slice(0, 3).map((name) => <FoodImage key={name} name={name} size={size} />)}
      {names.length > 3 && <span className="muted">+{names.length - 3}</span>}
    </span>
  );
}

export function PhotoCredits() {
  return (
    <details className="credits">
      <summary>About the pictures</summary>
      <p>
        Pictures show what a dish usually looks like, not the restaurant's own food. A few are drawings. They say
        nothing about ingredients: always use the allergy and diet information in the text.
      </p>
      <ul>
        {Object.entries(photos).filter(([, p]) => !p.illustration).map(([dish, p]) => (
          <li key={dish}>
            {dish}: <a href={p.source} target="_blank" rel="noreferrer">{p.author}</a>, <a href={p.license_url} target="_blank" rel="noreferrer">{p.license}</a>, cropped and resized
          </li>
        ))}
      </ul>
    </details>
  );
}
