import { useState } from "react";
import { api } from "./api.js";
import ProfileForm from "./ProfileForm.jsx";

const DEMO = { diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 500 };

export default function Auth({ onToken }) {
  const [mode, setMode] = useState("login");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function attempt(path, body) {
    setBusy(true);
    setError("");
    try {
      onToken((await api("POST", path, body)).token);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  function login(event) {
    event.preventDefault();
    const data = new FormData(event.target);
    attempt("/auth/login", { email: data.get("email"), password: data.get("password") });
  }

  return (
    <main className="auth">
      <section className="hero">
        <h1>Twiggy <span>Genie</span></h1>
        <p>Say what you feel like eating. Genie finds it, respects your diet and allergies, and never orders without your yes.</p>
        <button className="demo" disabled={busy} onClick={() => attempt("/eval/token", DEMO)}>Try it without an account</button>
        <small>Demo profile: vegetarian, peanut allergy, Bengaluru, ₹500. No real food or payment.</small>
      </section>
      <section className="panel">
        <h2>{mode === "login" ? "Log in" : "Create your account"}</h2>
        {mode === "login" ? (
          <form onSubmit={login}>
            <label>Email<input name="email" type="email" required autoComplete="email" /></label>
            <label>Password<input name="password" type="password" required autoComplete="current-password" /></label>
            {error && <p className="error" role="alert">{error}</p>}
            <button className="primary" disabled={busy}>Log in</button>
          </form>
        ) : (
          <ProfileForm withLogin submitLabel="Sign up" onSubmit={async (v) => onToken((await api("POST", "/auth/signup", v)).token)} />
        )}
        <button className="link" onClick={() => { setMode(mode === "login" ? "signup" : "login"); setError(""); }}>
          {mode === "login" ? "New here? Create an account" : "Already have an account? Log in"}
        </button>
      </section>
    </main>
  );
}
