import { useState } from "react";
import { api } from "./api.js";

const MCP_URL = `${window.location.origin}/mcp`;

// Setup text for clients that let you send a bearer token
const setups = (token) => [
  ["Cursor (mcp.json)", JSON.stringify(
    { mcpServers: { twiggy: { url: MCP_URL, headers: { Authorization: `Bearer ${token}` } } } }, null, 2)],
  ["Claude Code", `claude mcp add --transport http twiggy ${MCP_URL} --header "Authorization: Bearer ${token}"`],
  ["MCP Inspector", `npx @modelcontextprotocol/inspector --cli --server-url ${MCP_URL} --transport http --header "Authorization: Bearer ${token}" --method tools/list`],
];

export default function Connect() {
  const [token, setToken] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function attempt(action) {
    setNotice("");
    setError("");
    try {
      await action();
    } catch (e) {
      setError(e.message);
    }
  }

  const create = () => attempt(async () => {
    const result = await api("POST", "/auth/tokens");
    setToken(result.token);
    setNotice(`Token created. It works for ${result.valid_days} days and is shown only now.`);
  });
  const revoke = () => attempt(async () => {
    const { revoked } = await api("DELETE", "/auth/tokens");
    setToken("");
    setNotice(revoked ? `Disconnected ${revoked} other ${revoked === 1 ? "login" : "logins"}.` : "Nothing else was connected.");
  });

  return (
    <main className="panel page">
      <h2>Use Twiggy from another assistant</h2>
      <p>
        Twiggy speaks MCP, so any assistant that supports it can search, fill this cart and order for you.
        Your diet, allergies and confirmation rules are enforced by our server there too.
      </p>
      <h3>1. Server address</h3>
      <Snippet text={MCP_URL} />
      <h3>2. Your token</h3>
      <p className="muted">It lets an assistant order as you, so treat it like a password.</p>
      <div className="confirm">
        <button className="primary" onClick={create}>Create a token</button>
        <button onClick={revoke}>Disconnect everything else</button>
      </div>
      {notice && <p role="status">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {token && (
        <>
          <Snippet text={token} />
          <h3>3. Paste one of these</h3>
          {setups(token).map(([name, text]) => (
            <section key={name}>
              <h4>{name}</h4>
              <Snippet text={text} />
            </section>
          ))}
        </>
      )}
    </main>
  );
}

function Snippet({ text }) {
  const [label, setLabel] = useState("Copy");
  const copy = () => navigator.clipboard.writeText(text).then(() => setLabel("Copied"), () => setLabel("Select and copy"));
  return <div className="snippet"><pre>{text}</pre><button onClick={copy}>{label}</button></div>;
}
