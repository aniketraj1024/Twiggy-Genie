// All server communication. The token lives in localStorage and is sent as a bearer header.

const TOKEN = "twiggy_token";
const SESSION = "twiggy_session";

export const getToken = () => localStorage.getItem(TOKEN);

export function signIn(token) {
  localStorage.setItem(TOKEN, token);
  localStorage.setItem(SESSION, crypto.randomUUID());
}

export function signOut() {
  localStorage.removeItem(TOKEN);
  localStorage.removeItem(SESSION);
}

export const sessionId = () => localStorage.getItem(SESSION);

export function newSession() {
  localStorage.setItem(SESSION, crypto.randomUUID());
}

// The server words rule messages for an AI ("the user is allergic"). Rephrase them for the person.
export const toUser = (message) => message.replaceAll("the user is", "you are").replaceAll("the user's", "your");

function errorText(status, body) {
  if (body?.message) return toUser(body.message);
  if (Array.isArray(body?.detail)) {
    return body.detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join(". ");
  }
  return body?.detail || `Request failed (${status})`;
}

async function send(method, path, body, signal) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (getToken()) headers.Authorization = `Bearer ${getToken()}`;
  const response = await fetch(`/api${path}`, {
    method, headers, signal, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const details = await response.json().catch(() => null);
    const error = new Error(errorText(response.status, details));
    error.status = response.status;
    error.body = details; // for callers that handle a specific code
    throw error;
  }
  return response;
}

export async function api(method, path, body) {
  const response = await send(method, path, body);
  return response.status === 204 ? null : response.json();
}

// Reads a Server-Sent Events response. EventSource can't be used: it cannot send our bearer header.
export async function stream(method, path, body, onEvent, signal) {
  const response = await send(method, path, body, signal);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop(); // the last piece may be incomplete
    for (const event of events) {
      if (event.startsWith("data: ")) onEvent(JSON.parse(event.slice(6)));
    }
  }
}
