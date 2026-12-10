// base.js — what every module shares: page state, talking to the server and small helpers.
// It imports nothing, so it is always evaluated first.

export const $ = (s, el = document) => el.querySelector(s);

export const THREAD_LIFE = 20 * 60;        // a message is drawn as a thread for 20 minutes
export const MAX_COLS = 3;
// A card inside a hive sits wherever you drop it (relative to the hive's body); new ones go to the
// first free slot of a grid of CARD_W × CARD_H with these gaps (the vertical one leaves room for wires).
export const CARD_W = 340, CARD_H = 400, GAP_X = 16, GAP_Y = 48, PAD = 16;
export const cardKey = (sid) => "c:" + sid;
export const STATE_TEXT = {
  "working": "trabajando", "needs-you": "te necesita", "idle": "en reposo",
  "done": "terminada", "stopped": "parada", "failed": "falló", "closed": "cerrada",
};

// Page state. `S` is the last /api/state; the rest is what is going on right now.
export const st = {
  S: null,
  openDetail: null,       // sid of the session open full screen
  editing: false,         // editing its notes
  drag: null,             // the card being dragged: {sid, from}
  dragEnd: 0,             // dropping a card fires a click: it must not open the session
  wiring: null,           // {sid, slug, pt: {x, y}} while a wire is being drawn
  wireEnd: 0,             // dropping a wire fires a click: it must not open the session
};
export const panels = new Map();           // slug → .hive element
export const cards = new Map();            // sid → .card element
export const painted = new WeakMap();      // element → what was last painted into it

// ── helpers ─────────────────────────────────────────────────────────────
export function el(tag, cls, txt) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt != null) e.textContent = txt;
  return e;
}

export function ago(ts) {
  if (!ts) return "";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "ahora";
  if (s < 3600) return "hace " + Math.floor(s / 60) + " min";
  if (s < 86400) return "hace " + Math.floor(s / 3600) + " h";
  return "hace " + Math.floor(s / 86400) + " d";
}

let toastT = null;
export function toast(msg, bad) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.toggle("bad", !!bad);
  t.hidden = false;
  clearTimeout(toastT);
  toastT = setTimeout(() => (t.hidden = true), bad ? 6000 : 3200);
}

// press twice for anything a single click can't undo
export function confirmTwice(btn, txt, fn) {
  if (btn.dataset.armed) { delete btn.dataset.armed; btn.textContent = btn.dataset.txt; return fn(); }
  btn.dataset.txt = btn.textContent;
  btn.dataset.armed = "1";
  btn.textContent = txt;
  setTimeout(() => { if (btn.dataset.armed) { delete btn.dataset.armed; btn.textContent = btn.dataset.txt; } }, 3500);
}

export function closePops() { document.querySelectorAll(".pop").forEach((p) => p.remove()); }

// ── the server ──────────────────────────────────────────────────────────
export let TOKEN = document.querySelector('meta[name="lienzo-token"]').content;

// If Lienzo restarted with another token, fetch the current one from the page and retry once.
async function freshToken() {
  try {
    const html = await (await fetch("/", { cache: "no-store" })).text();
    const m = html.match(/name="lienzo-token" content="([^"]+)"/);
    if (m && m[1] !== TOKEN) { TOKEN = m[1]; return true; }
  } catch (e) { /* no server: let the request fail */ }
  return false;
}

export async function api(path, body, retried) {
  const r = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Lienzo": TOKEN }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({}));
  if (r.status === 403 && !retried && await freshToken()) return api(path, body, true);
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// ── looking things up in the state ──────────────────────────────────────
export function names() {
  const m = new Map();
  for (const h of st.S.hives) for (const s of h.sessions) m.set(s.id, s.name);
  for (const s of st.S.loose) m.set(s.id, s.name);
  return m;
}

// A loose session has no hive: it goes with BOARD (no slug, no messages, no wires).
export const BOARD = Object.freeze({ slug: null, name: null, messages: [], wires: [] });
export const boardKey = (sid) => "s:" + sid;
export const onBoard = (sid) => !!(st.S && st.S.layout[boardKey(sid)]);

export function find(sid) {
  for (const h of st.S.hives) for (const s of h.sessions) if (s.id === sid) return [h, s];
  const s = st.S.loose.find((x) => x.id === sid);
  return s ? [BOARD, s] : [null, null];
}

// who a session is wired to in its hive
export const wiresOf = (h, sid) => (h.wires || []).filter((p) => p.includes(sid)).map((p) => (p[0] === sid ? p[1] : p[0]));
