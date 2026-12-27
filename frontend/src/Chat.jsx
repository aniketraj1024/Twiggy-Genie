import { useEffect, useRef, useState } from "react";
import { api, sessionId, stream } from "./api.js";
import Usuals from "./Usuals.jsx";
import { canListen, canSpeak, listen, speak, stopSpeaking } from "./voice.js";

const IDEAS = [
  "Something spicy under ₹300 that arrives in 30 minutes",
  "A dessert under ₹150",
  "Kuch halka sa khana hai, jaldi",
  "What's quick and highly rated right now?",
];
const TOOL_NAMES = {
  search_restaurants: "Searching restaurants", get_menu: "Reading the menu", add_to_cart: "Updating the cart",
  view_cart: "Checking the cart", preview_order: "Preparing a preview", place_order: "Placing the order",
  track_order: "Tracking the order", cancel_order: "Cancelling the order",
};

export default function Chat({ hidden, profile, habitsVersion, onCart, onOrder }) {
  // Each message: { role, text, tools: [{ tool, args, ok, summary }], pending }
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [voiceReplies, setVoiceReplies] = useState(false);
  const [stopListening, setStopListening] = useState(null);
  const [notice, setNotice] = useState("");
  const bottom = useRef(null);

  useEffect(() => {
    api("GET", `/chat/${sessionId()}`).then(setMessages, () => {});
    return stopSpeaking;
  }, []);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [messages, busy, hidden]); // busy too: the confirm buttons appear when it ends

  // Change only the reply that is being written
  const updateLast = (change) => setMessages((all) => [...all.slice(0, -1), change(all.at(-1))]);

  async function send(text) {
    text = text.trim();
    if (!text || busy) return;
    stopSpeaking();
    setDraft("");
    setNotice("");
    setBusy(true);
    setMessages((all) => [...all, { role: "user", text }, { role: "assistant", text: "", tools: [] }]);
    let spoken = "";
    try {
      await stream("POST", "/chat", { session_id: sessionId(), message: text }, (event) => {
        if (event.type === "text") {
          spoken += event.text;
          updateLast((m) => ({ ...m, text: m.text + event.text }));
        } else if (event.type === "message" || event.type === "error") {
          const words = event.text ?? event.message;
          spoken += ` ${words}`;
          updateLast((m) => ({ ...m, text: m.text ? `${m.text}\n\n${words}` : words }));
        } else if (event.type === "tool_start") {
          updateLast((m) => ({ ...m, tools: [...m.tools, { tool: event.tool, args: event.args }] }));
        } else if (event.type === "tool_end") {
          updateLast((m) => ({ ...m, tools: [...m.tools.slice(0, -1), { ...m.tools.at(-1), ok: event.ok, summary: event.summary }] }));
        } else if (event.type === "cart") {
          onCart(event.cart);
        } else if (event.type === "order") {
          onOrder(event.order);
        } else if (event.type === "preview" || event.type === "second_confirmation") {
          updateLast((m) => ({ ...m, pending: event.type }));
        }
      });
    } catch (error) {
      updateLast((m) => ({ ...m, text: `${m.text}\n\n${error.message}`.trim() }));
    }
    setBusy(false);
    if (voiceReplies && spoken) speak(spoken);
  }

  function toggleMicrophone() {
    if (stopListening) return stopListening();
    stopSpeaking();
    setNotice("");
    const stop = listen({
      onText: (text, isFinal) => { setDraft(text); if (isFinal) send(text); },
      onEnd: () => setStopListening(null),
      onError: setNotice,
    });
    return setStopListening(() => stop);
  }

  const last = messages.at(-1);
  return (
    <main className="panel chat" hidden={hidden}>
      <div className="messages" aria-live="polite">
        {messages.length === 0 && (
          <div className="welcome">
            <h2>What are you hungry for?</h2>
            <p>
              Ordering for a {profile.diet === "nonveg" ? "non-veg" : profile.diet} diet in {profile.city}
              {profile.allergens.length > 0 && `, without ${profile.allergens.join(", ").replaceAll("_", " ")}`}.
            </p>
            {IDEAS.map((idea) => <button key={idea} className="idea" onClick={() => send(idea)}>{idea}</button>)}
            <Usuals refresh={habitsVersion} onCart={onCart} onAdded={() => send("Show me the preview of my cart")} />
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`message ${m.role}`}>
            {m.tools?.length > 0 && <ToolTrace tools={m.tools} />}
            {m.text && <Formatted text={m.text} />}
            {busy && m === last && !m.text && <p className="typing">Genie is thinking…</p>}
          </div>
        ))}
        {last?.pending && !busy && (
          <div className="confirm">
            <button className="primary" onClick={() => send("yes")}>
              {last.pending === "second_confirmation" ? "Yes, I'm sure. Place it" : "Yes, place this order"}
            </button>
            <button onClick={() => send("No, don't order it yet")}>Not yet</button>
          </div>
        )}
        <div ref={bottom} />
      </div>
      {notice && <p className="error" role="alert">{notice}</p>}
      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(draft); }}>
        <input
          aria-label="Message Genie" placeholder={stopListening ? "Listening…" : "Try: make it two, or something less spicy"}
          maxLength={1000} value={draft} onChange={(e) => setDraft(e.target.value)}
        />
        {canListen && (
          <button type="button" className={stopListening ? "listening" : ""} disabled={busy} onClick={toggleMicrophone}
            aria-label={stopListening ? "Stop listening" : "Speak your order"} aria-pressed={Boolean(stopListening)}>🎤</button>
        )}
        {canSpeak && (
          <button type="button" aria-label="Read replies aloud" aria-pressed={voiceReplies}
            onClick={() => { stopSpeaking(); setVoiceReplies(!voiceReplies); }}>{voiceReplies ? "🔊" : "🔈"}</button>
        )}
        <button className="primary" disabled={busy || !draft.trim()}>Send</button>
      </form>
    </main>
  );
}

function ToolTrace({ tools }) {
  return (
    <ol className="tools" aria-label="What Genie did">
      {tools.map((t, i) => (
        <li key={i} className={t.ok === undefined ? "running" : t.ok ? "ok" : "failed"}>
          <details>
            <summary>{TOOL_NAMES[t.tool] ?? t.tool}{t.summary && <span>{t.summary}</span>}</summary>
            <code>{t.tool}({JSON.stringify(t.args)})</code>
          </details>
        </li>
      ))}
    </ol>
  );
}

// Shows **bold** and "- " lists. Builds React elements, never raw HTML, so text cannot inject anything.
function Formatted({ text }) {
  const bold = (line) => line.split("**").map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
  return text.trim().split("\n").map((line, i) => (
    line.startsWith("- ") ? <p key={i} className="bullet">{bold(line.slice(2))}</p> : line && <p key={i}>{bold(line)}</p>
  ));
}
