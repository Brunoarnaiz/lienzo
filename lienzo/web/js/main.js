// main.js — Lienzo v2: hives on a board, their sessions with their notes, each session full screen
// with its terminal, and the messages between sessions drawn as threads.
//
// Modules (nothing is compiled: the browser loads them as they are):
//   base.js     state, server and helpers        view.js      panning and zoom
//   hives.js    the panel of each hive           cards.js     the card of each session
//   wires.js    wires and threads (SVG)          sidebar.js   the sidebar
//   detail.js   one session, full screen         terminal.js  claude attach over a WebSocket
//   folders.js  the folder browser               dialogs.js   + Hive and + session
import { $, BOARD, boardKey, cardKey, el, names, panels, st, cards, toast, wiresOf } from "./base.js";
import { drawLines, initWires } from "./wires.js";
import { fitBody, placeCards, placeNew, newPanel, paintChat } from "./hives.js";
import { initDialogs } from "./dialogs.js";
import { openDetail, initDetail, paintDetail } from "./detail.js";
import { paintSidebar } from "./sidebar.js";
import { initCards, paintCard, newCard } from "./cards.js";
import { initTerminal, terminalConnected } from "./terminal.js";
import { initView, world } from "./view.js";

const POLL = 2000;          // without /api/events (or while it reconnects): ask every 2 s
const BACKUP = 15000;       // with /api/events: still ask once in a while
const CLOCK = 30000;        // repaint the "3 min ago"s

// ── painting ────────────────────────────────────────────────────────────
export function render() {
  const S = st.S;
  const nm = names();
  const alive = new Set();
  const toPlace = [];

  for (const h of S.hives) {
    alive.add(h.slug);
    const p = panels.get(h.slug) || newPanel(h);
    const pos = S.layout[h.slug];
    if (pos && !p.matches(".dragging")) { p.style.left = pos.x + "px"; p.style.top = pos.y + "px"; }
    else if (!pos && !p.style.left) toPlace.push(p);
    const h2 = $(".hive-title h2", p);
    if (h2.contentEditable !== "true" && h2.textContent !== h.name) h2.textContent = h.name;
    const nw = (h.wires || []).length;
    p.classList.toggle("has-wires", nw > 0);
    const path = h.folder + " · " + h.sessions.length + (h.sessions.length === 1 ? " sesión" : " sesiones") +
      (nw ? " · " + nw + (nw === 1 ? " conexión" : " conexiones") : h.sessions.length > 1 ? " · sin conexiones: todas hablan con todas" : "");
    if ($(".path", p).textContent !== path) $(".path", p).textContent = path;

    const body = $(".hive-body", p);
    if (!h.sessions.length) {
      if (!$(".hive-empty", body)) {
        body.innerHTML = "";
        const v = el("div", "hive-empty");
        v.innerHTML = "Aún no hay sesiones.<br>Lanza una con <b>+ sesión</b>, arrastra aquí una suelta<br>o escribe <code>/hive " + h.slug + "</code> en cualquier sesión de Claude.";
        body.append(v);
      }
    } else {
      const v = $(".hive-empty", body);
      if (v) v.remove();
      const fresh = [];
      for (const s of h.sessions) {
        const t = cards.get(s.id) || newCard(s.id);
        paintCard(t, s, h, nm);
        t.classList.toggle("wired", wiresOf(h, s.id).length > 0);
        if (st.drag && st.drag.sid === s.id) continue;          // in the air: it lands on its own
        t.classList.remove("on-board");
        if (t.parentElement !== body) body.append(t);
        const pos = S.layout[cardKey(s.id)];
        if (pos) { t.style.left = pos.x + "px"; t.style.top = pos.y + "px"; }
        else fresh.push(t);
      }
      placeCards(p, h.sessions.length, fresh);
    }
    fitBody(p);
    paintChat(p, h, nm);
  }
  for (const [slug, p] of panels) if (!alive.has(slug)) { p.remove(); panels.delete(slug); }
  const inUse = new Set(S.hives.flatMap((h) => h.sessions.map((s) => s.id)));
  // the loose sessions you placed on the board
  for (const s of S.loose) {
    const pos = S.layout[boardKey(s.id)];
    if (!pos) continue;
    inUse.add(s.id);
    const t = cards.get(s.id) || newCard(s.id);
    paintCard(t, s, BOARD, nm);
    if (st.drag && st.drag.sid === s.id) continue;
    t.classList.add("on-board");
    t.classList.remove("wired");
    if (t.parentElement !== world) world.append(t);
    t.style.left = pos.x + "px";
    t.style.top = pos.y + "px";
  }
  for (const [sid, t] of cards) if (!inUse.has(sid)) { t.remove(); cards.delete(sid); }

  placeNew(toPlace);
  paintSidebar();
  drawLines();
  if (st.openDetail) paintDetail();
}

// ── keeping up with the server ──────────────────────────────────────────
// If Lienzo is updated while the tab is open, the tab reloads itself to pick up the new UI; but not
// in the middle of something (editing notes, a dialog open, or the terminal connected).
let version = null, warned = false;
function newVersion(v) {
  if (!v) return false;
  if (version === null) { version = v; return false; }
  if (v === version) return false;
  const busy = st.editing || document.querySelector("dialog[open]") || terminalConnected();
  if (!busy) { location.reload(); return true; }
  if (!warned) { warned = true; toast("Lienzo se actualizó a la " + v + ": recarga la página cuando termines"); }
  return false;
}

function connected(yes) {
  $("#connection").classList.toggle("off", !yes);
  if (!yes) $("#summary").textContent = "no llego al servidor";
}

function receive(S) {
  st.S = S;
  connected(true);
  if (newVersion(S.version)) return;
  render();
}

// The server says when something changes (/api/events, Server-Sent Events): no need to ask.
// If that fails, EventSource reconnects on its own, and meanwhile we ask every 2 s.
let source = null;
const listening = () => !!(source && source.readyState === 1);
function listen() {
  if (!window.EventSource) return;
  source = new EventSource("/api/events");
  source.onmessage = (e) => {
    let S;
    try { S = JSON.parse(e.data); } catch (x) { return; }
    receive(S);
  };
  source.onopen = () => { clearTimeout(pollT); pollT = setTimeout(refresh, BACKUP); };
  source.onerror = () => { if (source.readyState !== 1) refresh(); };
}

let pollT = null;
export async function refresh() {
  clearTimeout(pollT);
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    if (!r.ok) throw new Error(r.statusText);
    receive(await r.json());
  } catch (e) {
    connected(false);
  }
  pollT = setTimeout(refresh, listening() ? BACKUP : POLL);
}

// ── start ───────────────────────────────────────────────────────────────
initView();
initCards();
initWires();
initDetail();
initTerminal();
initDialogs();
document.addEventListener("click", (e) => { if (!e.target.closest(".pop")) document.querySelectorAll(".pop").forEach((p) => p.remove()); });
listen();
refresh().then(() => {
  const m = location.pathname.match(/^\/s\/([0-9a-f-]+)/);
  if (m) openDetail(m[1], false);
});
setInterval(() => { if (st.S && !document.hidden) render(); }, CLOCK);
