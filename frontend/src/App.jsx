import { useCallback, useEffect, useState } from "react";
import { api, getToken, newSession, signIn, signOut } from "./api.js";
import Auth from "./Auth.jsx";
import Browse from "./Browse.jsx";
import CartPanel from "./CartPanel.jsx";
import Chat from "./Chat.jsx";
import Orders, { isActive, OrderTracker } from "./Orders.jsx";
import ProfileForm from "./ProfileForm.jsx";

export default function App() {
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(Boolean(getToken()));
  const [page, setPage] = useState("chat");
  const [chatKey, setChatKey] = useState(0); // a new key gives a fresh Chat component
  const [cart, setCart] = useState(null);
  const [orders, setOrders] = useState([]);
  const [cartOpen, setCartOpen] = useState(false); // small screens only

  const leave = useCallback(() => {
    signOut();
    setProfile(null);
    setCart(null);
    setOrders([]);
    setPage("chat");
  }, []);

  const load = useCallback(async () => {
    try {
      const [p, c, o] = await Promise.all([api("GET", "/profile"), api("GET", "/cart"), api("GET", "/orders")]);
      setProfile(p);
      setCart(c);
      setOrders(o);
    } catch (error) {
      if (error.status === 401) leave();
      else setTimeout(load, 3000); // the server may be waking up
      if (error.status !== 401) return;
    }
    setLoading(false);
  }, [leave]);

  useEffect(() => {
    if (getToken()) load();
  }, [load]);

  // Add a new order, or replace the one we already show
  const updateOrder = useCallback((order) => {
    setOrders((all) => (all.some((o) => o.order_id === order.order_id)
      ? all.map((o) => (o.order_id === order.order_id ? order : o))
      : [order, ...all]));
  }, []);

  if (loading) return <main className="center"><p>Waking up the kitchen…</p></main>;
  if (!profile) {
    return <Auth onToken={(token) => { signIn(token); setLoading(true); load(); }} />;
  }

  // Changes when a new order is delivered or the profile is edited, so usual orders are checked again
  const habitsVersion = JSON.stringify([profile, orders.filter((o) => o.status === "DELIVERED").length]);
  const active = orders.filter(isActive);
  const count = cart?.items.reduce((n, i) => n + i.quantity, 0) ?? 0;
  return (
    <div className={`app ${cartOpen ? "cart-open" : ""}`}>
      <header>
        <h1>Twiggy <span>Genie</span></h1>
        <nav>
          {page === "chat" && (
            <button className="new-chat" onClick={() => { newSession(); setChatKey((k) => k + 1); setCartOpen(false); }}>New chat</button>
          )}
          {[["chat", "Genie"], ["browse", "Browse"],
            ["orders", active.length ? `Orders (${active.length})` : "Orders"], ["profile", "Profile"]].map(([id, name]) => (
            <button key={id} aria-current={page === id ? "page" : undefined} onClick={() => { setPage(id); setCartOpen(false); }}>{name}</button>
          ))}
          <button onClick={() => { api("POST", "/auth/logout").catch(() => {}); leave(); }}>Log out</button>
          <button className="cart-toggle" aria-expanded={cartOpen} onClick={() => setCartOpen(!cartOpen)}>
            Cart ({count})
          </button>
        </nav>
      </header>
      <div className="columns">
        {/* The chat stays in place while hidden, so switching tabs doesn't interrupt a reply */}
        <Chat key={chatKey} hidden={page !== "chat"} profile={profile} habitsVersion={habitsVersion} onCart={setCart} onOrder={updateOrder} />
        {page === "browse" && <Browse profile={profile} habitsVersion={habitsVersion} cart={cart} onCart={setCart} />}
        {page === "orders" && <Orders orders={orders} onOrder={updateOrder} onStart={() => setPage("chat")} />}
        {page === "profile" && (
          <main className="panel page">
            <h2>Your profile</h2>
            <p>Genie only shows dishes that fit your diet and allergies. The server enforces both.</p>
            <ProfileForm
              initial={profile} submitLabel="Save"
              onSubmit={async (values) => {
                setProfile(await api("PUT", "/profile", values));
                setCart(await api("GET", "/cart"));
                setPage("chat");
              }}
            />
          </main>
        )}
        <CartPanel open={cartOpen} cart={cart} onCart={setCart} orders={orders}
          onViewOrders={() => { setPage("orders"); setCartOpen(false); }}
          onPlaced={(order) => {
            updateOrder(order);
            api("GET", "/cart").then(setCart, () => {}); // the server has started a new, empty cart
            setPage("orders");
            setCartOpen(false);
          }} />
        {active.map((o) => <OrderTracker key={o.order_id} orderId={o.order_id} onOrder={updateOrder} />)}
      </div>
    </div>
  );
}
