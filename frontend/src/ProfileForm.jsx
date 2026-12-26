import { useState } from "react";

const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const DIETS = [["veg", "Vegetarian"], ["eggetarian", "Eggetarian"], ["jain", "Jain"], ["nonveg", "Non-vegetarian"]];
const ALLERGENS = [
  ["dairy", "Dairy"], ["egg", "Egg"], ["gluten", "Gluten"], ["peanut", "Peanut"],
  ["shellfish", "Shellfish"], ["soy", "Soy"], ["tree_nut", "Tree nuts"],
];

// Used for sign-up (with email and password) and for editing the profile.
export default function ProfileForm({ initial, withLogin, submitLabel, onSubmit }) {
  const known = ALLERGENS.map(([id]) => id);
  const [form, setForm] = useState({
    email: "", password: "",
    address: initial?.address ?? "", city: initial?.city ?? "Bengaluru", diet: initial?.diet ?? "veg",
    default_budget: initial?.default_budget ?? "",
    allergens: (initial?.allergens ?? []).filter((a) => known.includes(a)),
    other: (initial?.allergens ?? []).filter((a) => !known.includes(a)).join(", "),
  });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (field) => (event) => setForm({ ...form, [field]: event.target.value });

  async function submit(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    const { email, password, other, ...profile } = form;
    try {
      await onSubmit({
        ...profile,
        ...(withLogin ? { email, password } : {}),
        default_budget: form.default_budget === "" ? null : Number(form.default_budget),
        allergens: [...form.allergens, ...other.split(",").map((a) => a.trim()).filter(Boolean)],
      });
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit}>
      {withLogin && (
        <>
          <label>Email<input type="email" required autoComplete="email" value={form.email} onChange={set("email")} /></label>
          <label>Password (8 characters or more)
            <input type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={set("password")} />
          </label>
        </>
      )}
      <label>Delivery address<input required minLength={3} maxLength={300} autoComplete="street-address" value={form.address} onChange={set("address")} /></label>
      <div className="row">
        <label>City<select value={form.city} onChange={set("city")}>{CITIES.map((c) => <option key={c}>{c}</option>)}</select></label>
        <label>Diet
          <select value={form.diet} onChange={set("diet")}>{DIETS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>
        </label>
        <label>Usual budget (₹)<input type="number" min="1" max="100000" placeholder="Optional" value={form.default_budget} onChange={set("default_budget")} /></label>
      </div>
      <fieldset>
        <legend>Allergies</legend>
        {ALLERGENS.map(([id, name]) => (
          <label key={id} className="check">
            <input
              type="checkbox" checked={form.allergens.includes(id)}
              onChange={(e) => setForm({
                ...form,
                allergens: e.target.checked ? [...form.allergens, id] : form.allergens.filter((a) => a !== id),
              })}
            />
            {name}
          </label>
        ))}
      </fieldset>
      <label>Other allergies<input placeholder="For example fish" value={form.other} onChange={set("other")} /></label>
      {form.other.trim() && (
        <p className="warning">Our menus don't label this. To keep you safe, Genie won't be able to order for you.</p>
      )}
      {error && <p className="error" role="alert">{error}</p>}
      <button className="primary" disabled={saving}>{saving ? "Saving…" : submitLabel}</button>
    </form>
  );
}
