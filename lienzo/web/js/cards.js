// cards.js — each session's card: painting it, dragging it (anywhere inside its hive, to another
// hive, onto the board or to the sidebar) and closing its session like Ctrl+X in `claude agents`.
import { $, STATE_TEXT, api, find, boardKey, cardKey, el, onBoard, painted, panels, ago, st, cards, toast } from "./base.js";
import { drawLines, startWire } from "./wires.js";
import { openDetail, closeDetail } from "./detail.js";
import { addToHive, bodyOrigin } from "./hives.js";
import { refresh, render } from "./main.js";
import { board, toWorld, view, world } from "./view.js";

export function newCard(sid) {
  const t = el("article", "card");
  t.dataset.sid = sid;
  t.tabIndex = 0;
  t.addEventListener("click", () => {
    if (Date.now() - st.wireEnd > 400 && Date.now() - st.dragEnd > 300) openDetail(t.dataset.sid);
  });
  t.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === t) openDetail(t.dataset.sid); });
  t.addEventListener("pointerdown", (e) => grab(e, t));
  cards.set(sid, t);
  return t;
}

// ── dragging a card ─────────────────────────────────────────────────────
// It follows the pointer (on the board's own layer, so it can cross hives) and lands wherever you
// let go: inside its hive it just stays there; on another hive it joins it; on the board it becomes
// a loose card; on the sidebar it leaves the board. Letting go just outside its own hive (within
// STAY) keeps it in: leaving a hive takes a clear drop away from it.
const STAY = 80;
const NUDGE = 5;          // px the pointer has to travel before it is a drag and not a click

function grab(ev, t) {
  if (ev.button !== 0 || st.wiring || ev.target.closest("button, a, input, textarea, .plug")) return;
  ev.preventDefault();                       // no text selection, no native drag
  const sid = t.dataset.sid, x0 = ev.clientX, y0 = ev.clientY;
  let lifted = false, off = null, target = null;
  const lift = () => {
    const [h] = find(sid);
    const r = t.getBoundingClientRect(), at = toWorld({ clientX: r.left, clientY: r.top }), p = toWorld(ev);
    off = { x: p.x - at.x, y: p.y - at.y };
    st.drag = { sid, from: (h && h.slug) || "board" };
    t.style.height = r.height / view.z + "px";
    t.classList.add("lifted");
    document.body.classList.add("moving-card");
    world.append(t);
    lifted = true;
  };
  const move = (e) => {
    if (!lifted) {
      if (Math.hypot(e.clientX - x0, e.clientY - y0) < NUDGE) return;
      lift();
    }
    const p = toWorld(e);
    t.style.left = p.x - off.x + "px";
    t.style.top = p.y - off.y + "px";
    target = dropTarget(e, st.drag.from);
    for (const q of panels.values()) q.classList.toggle("over", target.kind === "hive" && q.dataset.slug === target.slug);
    $(".sidebar").classList.toggle("over", target.kind === "sidebar");
    drawLines();
  };
  const drop = async (e) => {
    removeEventListener("pointermove", move);
    removeEventListener("pointerup", drop);
    removeEventListener("pointercancel", drop);
    if (!lifted) return;
    st.dragEnd = Date.now();
    for (const q of panels.values()) q.classList.remove("over");
    $(".sidebar").classList.remove("over");
    document.body.classList.remove("moving-card");
    const at = { x: parseFloat(t.style.left), y: parseFloat(t.style.top) };
    try {
      if (e.type === "pointerup" && target) await land(sid, st.drag.from, target, at);
    } finally {
      t.classList.remove("lifted");
      t.style.height = "";
      st.drag = null;
      render();
    }
  };
  addEventListener("pointermove", move);
  addEventListener("pointerup", drop);
  addEventListener("pointercancel", drop);
}

// what is under the pointer: {kind: "hive", slug} | {kind: "sidebar"} | {kind: "board"}
function dropTarget(e, from) {
  const under = document.elementFromPoint(e.clientX, e.clientY);       // the lifted card lets it through
  if (under && under.closest(".sidebar")) return { kind: "sidebar" };
  const hive = under && under.closest(".hive");
  if (hive) return { kind: "hive", slug: hive.dataset.slug };
  const own = panels.get(from);
  if (own) {
    const r = own.getBoundingClientRect(), m = Math.max(40, STAY * view.z);
    if (e.clientX > r.left - m && e.clientX < r.right + m && e.clientY > r.top - m && e.clientY < r.bottom + m) {
      return { kind: "hive", slug: from };
    }
  }
  return { kind: "board" };
}

async function land(sid, from, target, at) {
  const forget = st.S.layout[cardKey(sid)] ? [cardKey(sid)] : [];
  if (target.kind === "hive") {
    const o = bodyOrigin(panels.get(target.slug));
    const pos = { x: Math.max(0, Math.round(at.x - o.x)), y: Math.max(0, Math.round(at.y - o.y)) };
    if (target.slug !== from) return addToHive(target.slug, sid, pos);
    st.S.layout[cardKey(sid)] = pos;                       // moved inside its own hive
    return api("/api/layout", { pos: { [cardKey(sid)]: pos } }).catch((err) => toast(err.message, true));
  }
  if (target.kind === "board") {
    if (forget.length) { delete st.S.layout[cardKey(sid)]; await api("/api/layout", { delete: forget }).catch(() => {}); }
    return putOnBoard(sid, from, at.x, at.y);
  }
  // the sidebar: out of its hive (or off the board), it stays only in the list
  try {
    if (from !== "board") { await api("/api/hive", { action: "remove", id: sid }); toast("fuera de la colmena (sus notas se conservan)"); }
    if (forget.length) { delete st.S.layout[cardKey(sid)]; await api("/api/layout", { delete: forget }); }
    if (onBoard(sid)) await takeOffBoard(sid);
  } catch (err) { toast(err.message, true); }
  return refresh();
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
      toast("«" + s.name + "» borrada de la lista (sus notas se conservan en notes/loose)");
      if (st.openDetail === sid) closeDetail();
    } catch (e) { toast(e.message, true); }
    return refresh();
  }
  if (s.alive) {
    try { await api("/api/close", { id: sid }); }
    catch (e) { return toast(e.message, true); }
    toast("«" + s.name + "» parada · pulsa otra vez antes de 3 s para borrarla también de la lista");
  } else {
    toast("ya estaba parada · pulsa otra vez antes de 3 s para borrarla de la lista");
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
    const b = el("button", "card-close" + (armed(s.id) ? " armed" : ""), armed(s.id) ? "borrar" : "✕");
    b.title = armed(s.id) ? "Borrarla de la lista (claude rm)" : (s.alive ? "Cerrar la sesión (claude stop)" : "Borrarla de la lista");
    b.onclick = (e) => { e.stopPropagation(); closeSession(s.id); };
    head.append(b);
  }
  const sub = el("div", "card-sub");
  sub.append(el("span", null, s.cwd || "—"));
  if (s.kind === "terminal") sub.append(el("span", null, "· en una terminal"));
  else if (s.job) sub.append(el("span", null, "· " + s.job));
  const md = el("div", "card-md md");
  md.innerHTML = h.slug ? MD.render(s.notes || "_(notas vacías)_")
    : MD.render("_Suelta en el lienzo, sin colmena: sin notas ni conexiones. Arrástrala a una colmena para darle las dos cosas._");
  const foot = el("div", "card-foot");
  const u = el("span", "last");
  if (last) {
    const mine = last.from === s.id;
    const other = mine ? (nm.get(last.to) || last.recipient) : (nm.get(last.from) || "?");
    u.append(el("b", null, mine ? "→ " + other : "← " + other), document.createTextNode(" " + last.text));
  } else {
    u.textContent = s.detail || "aún sin mensajes";
  }
  foot.append(u, el("span", null, when));
  t.append(head, sub, md, foot);
  if (h.slug) {
    const plug = el("span", "plug");
    plug.title = "Arrástralo sobre otra sesión de la colmena para conectarlas";
    plug.addEventListener("pointerdown", (e) => startWire(e, s.id, h.slug));
    plug.addEventListener("click", (e) => e.stopPropagation());
    plug.addEventListener("dragstart", (e) => e.preventDefault());
    t.append(plug);
  }
}

// ── loose sessions on the board ─────────────────────────────────────────
export async function putOnBoard(sid, from, x, y) {
  st.S.layout[boardKey(sid)] = { x: Math.round(x), y: Math.round(y) };     // so it doesn't jump back while saving
  try {
    if (from && from !== "board") await api("/api/hive", { action: "remove", id: sid });
    const pos = { x: Math.round(x), y: Math.round(y) };
    st.S.layout[boardKey(sid)] = pos;
    await api("/api/layout", { pos: { [boardKey(sid)]: pos } });
    if (from && from !== "board") toast("fuera de la colmena: ahora está suelta en el lienzo (sus notas se conservan)");
  } catch (e) { toast(e.message, true); }
  refresh();
}

export async function takeOffBoard(sid) {
  delete st.S.layout[boardKey(sid)];
  await api("/api/layout", { delete: [boardKey(sid)] });
}

const carriesSession = (e) => e.dataTransfer && e.dataTransfer.types.includes("text/x-session");

// a loose session dragged from the sidebar (native drag and drop) onto the board
export function initCards() {
  board.addEventListener("dragover", (e) => { if (carriesSession(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; } });
  board.addEventListener("drop", (e) => {
    if (!carriesSession(e)) return;
    e.preventDefault();
    const p = toWorld(e);
    putOnBoard(e.dataTransfer.getData("text/x-session"), null, p.x - 170, p.y - 20);
  });
}
