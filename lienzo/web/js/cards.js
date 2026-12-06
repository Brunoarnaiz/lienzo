// cards.js — each session's card: painting it, dragging it (to another hive, onto the board or to
// the sidebar) and closing its session like Ctrl+X in `claude agents`.
import { $, STATE_TEXT, api, find, boardKey, el, onBoard, painted, ago, st, cards, toast } from "./base.js";
import { startWire } from "./wires.js";
import { openDetail, closeDetail } from "./detail.js";
import { refresh } from "./main.js";
import { board, view } from "./view.js";

export function newCard(sid) {
  const t = el("article", "card");
  t.dataset.sid = sid;
  t.tabIndex = 0;
  t.draggable = true;
  t.addEventListener("click", () => { if (Date.now() - st.wireEnd > 400) openDetail(t.dataset.sid); });
  t.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === t) openDetail(t.dataset.sid); });
  t.addEventListener("dragstart", (e) => {
    if (st.wiring) { e.preventDefault(); return; }
    const [h] = find(t.dataset.sid);
    const r = t.getBoundingClientRect();
    st.drag = { sid: t.dataset.sid, from: (h && h.slug) || "board", dx: (e.clientX - r.left) / view.z, dy: (e.clientY - r.top) / view.z };
    e.dataTransfer.setData("text/x-session", t.dataset.sid);
    e.dataTransfer.effectAllowed = "copyMove";
    t.classList.add("dragged");
  });
  t.addEventListener("dragend", () => { t.classList.remove("dragged"); st.drag = null; });
  cards.set(sid, t);
  return t;
}

// ── closing a session ───────────────────────────────────────────────────
// 1st click: stops it (claude stop; it stays in the list and can be resumed from its view).
// 2nd click within 3 s: deletes it from the list (claude rm) and it leaves the hive.
const WINDOW = 3000;
const pendingDelete = new Map();    // sid → until when the 2nd click counts (ms)
export const armed = (sid) => (pendingDelete.get(sid) || 0) > Date.now();
export const closable = (s) => s.kind === "job" && (s.alive || s.in_agents);

export async function closeSession(sid) {
  const [, s] = find(sid);
  if (!s) return;
  if (armed(sid)) {
    pendingDelete.delete(sid);
    try {
      await api("/api/close", { id: sid, delete: true });
      toast("“" + s.name + "” deleted from the list (its notes are kept in notes/loose)");
      if (st.openDetail === sid) closeDetail();
    } catch (e) { toast(e.message, true); }
    return refresh();
  }
  if (s.alive) {
    try { await api("/api/close", { id: sid }); }
    catch (e) { return toast(e.message, true); }
    toast("“" + s.name + "” stopped · click again within 3 s to delete it from the list too");
  } else {
    toast("already stopped · click again within 3 s to delete it from the list");
  }
  pendingDelete.set(sid, Date.now() + WINDOW);
  refresh();
  setTimeout(refresh, WINDOW + 100);
}

// ── painting ────────────────────────────────────────────────────────────
export function paintCard(t, s, h, nm) {
  const last = [...h.messages].reverse().find((m) => m.from === s.id || m.to === s.id);
  const when = h.slug ? ago(s.notes_mtime) : ago(s.changed);
  const sig = JSON.stringify([h.slug, s.name, s.state, s.cwd, s.job, s.kind, s.notes, s.detail, last && last.t,
    s.alive, s.in_agents, armed(s.id), when]);
  if (painted.get(t) === sig) return;
  painted.set(t, sig);
  t.className = "card " + s.state;
  t.innerHTML = "";
  const head = el("div", "card-head");
  head.append(el("span", "state-dot " + s.state), el("span", "name", s.name), el("span", "state " + s.state, STATE_TEXT[s.state] || s.state));
  if (closable(s)) {
    const b = el("button", "card-close" + (armed(s.id) ? " armed" : ""), armed(s.id) ? "delete" : "✕");
    b.title = armed(s.id) ? "Delete it from the list (claude rm)" : (s.alive ? "Close the session (claude stop)" : "Delete it from the list");
    b.onclick = (e) => { e.stopPropagation(); closeSession(s.id); };
    head.append(b);
  }
  const sub = el("div", "card-sub");
  sub.append(el("span", null, s.cwd || "—"));
  if (s.kind === "terminal") sub.append(el("span", null, "· in a terminal"));
  else if (s.job) sub.append(el("span", null, "· " + s.job));
  const md = el("div", "card-md md");
  md.innerHTML = h.slug ? MD.render(s.notes || "_(empty notes)_")
    : MD.render("_Loose on the board, no hive: no notes and no wires. Drag it into a hive to give it both._");
  const foot = el("div", "card-foot");
  const u = el("span", "last");
  if (last) {
    const mine = last.from === s.id;
    const other = mine ? (nm.get(last.to) || last.recipient) : (nm.get(last.from) || "?");
    u.append(el("b", null, mine ? "→ " + other : "← " + other), document.createTextNode(" " + last.text));
  } else {
    u.textContent = s.detail || "no messages yet";
  }
  foot.append(u, el("span", null, when));
  t.append(head, sub, md, foot);
  if (h.slug) {
    const plug = el("span", "plug");
    plug.title = "Drag onto another session of the hive to wire them up";
    plug.addEventListener("pointerdown", (e) => startWire(e, s.id, h.slug));
    plug.addEventListener("click", (e) => e.stopPropagation());
    plug.addEventListener("dragstart", (e) => e.preventDefault());
    t.append(plug);
  }
}

// ── loose sessions on the board ─────────────────────────────────────────
export async function putOnBoard(sid, from, x, y) {
  try {
    if (from && from !== "board") await api("/api/hive", { action: "remove", id: sid });
    const pos = { x: Math.round(x), y: Math.round(y) };
    st.S.layout[boardKey(sid)] = pos;
    await api("/api/layout", { pos: { [boardKey(sid)]: pos } });
    if (from && from !== "board") toast("out of the hive: it is loose on the board now (its notes are kept)");
  } catch (e) { toast(e.message, true); }
  refresh();
}

export async function takeOffBoard(sid) {
  delete st.S.layout[boardKey(sid)];
  await api("/api/layout", { delete: [boardKey(sid)] });
}

const carriesSession = (e) => e.dataTransfer && e.dataTransfer.types.includes("text/x-session");

export function initCards() {
  board.addEventListener("dragover", (e) => { if (carriesSession(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; } });
  board.addEventListener("drop", (e) => {
    if (!carriesSession(e)) return;
    e.preventDefault();
    const sid = e.dataTransfer.getData("text/x-session");
    const a = st.drag && st.drag.sid === sid ? st.drag : { from: null, dx: 170, dy: 20 };
    putOnBoard(sid, a.from, (e.clientX - view.x) / view.z - a.dx, (e.clientY - view.y) / view.z - a.dy);
  });
  // dropping it on the sidebar: it leaves its hive or the board and stays only in the list
  const side = $(".sidebar");
  side.addEventListener("dragover", (e) => { if (carriesSession(e) && st.drag) { e.preventDefault(); side.classList.add("over"); } });
  side.addEventListener("dragleave", (e) => { if (!side.contains(e.relatedTarget)) side.classList.remove("over"); });
  side.addEventListener("drop", async (e) => {
    side.classList.remove("over");
    if (!carriesSession(e) || !st.drag) return;
    e.preventDefault();
    const { sid, from } = st.drag;
    try {
      if (from !== "board") { await api("/api/hive", { action: "remove", id: sid }); toast("out of the hive (its notes are kept)"); }
      if (onBoard(sid)) await takeOffBoard(sid);
    } catch (err) { toast(err.message, true); }
    refresh();
  });
}
