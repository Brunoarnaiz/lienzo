// wires.js — drawing and removing wires (who may talk to whom inside a hive), and painting the
// wires and the message threads in the SVG.
import { $, THREAD_LIFE, api, find, names, st, cards, toast } from "./base.js";
import { refresh } from "./main.js";
import { toWorld, worldBox } from "./view.js";

export function startWire(ev, sid, slug) {
  if (ev.button !== 0) return;
  ev.preventDefault();
  ev.stopPropagation();
  st.wiring = { sid, slug, pt: toWorld(ev) };
  document.body.classList.add("wiring");
  for (const [oid, t] of cards) {
    const [h] = find(oid);
    t.classList.toggle("target", oid !== sid && !!h && h.slug === slug);
  }
  const move = (e) => { st.wiring.pt = toWorld(e); drawLines(); };
  const drop = async (e) => {
    removeEventListener("pointermove", move);
    removeEventListener("pointerup", drop);
    removeEventListener("pointercancel", drop);
    document.body.classList.remove("wiring");
    st.wireEnd = Date.now();
    for (const t of cards.values()) t.classList.remove("target");
    const under = document.elementFromPoint(e.clientX, e.clientY);
    const t = under && under.closest(".card");
    st.wiring = null;
    drawLines();
    if (e.type !== "pointerup" || !t || t.dataset.sid === sid) return;
    const [h, other] = find(t.dataset.sid);
    if (!h || h.slug !== slug) return toast("solo se pueden conectar sesiones de la misma colmena", true);
    try {
      await api("/api/hive", { action: "connect", slug, a: sid, b: t.dataset.sid });
      const [, me] = find(sid);
      toast("conectadas: «" + me.name + "» ⟷ «" + other.name + "»");
    } catch (err) { toast(err.message, true); }
    refresh();
  };
  addEventListener("pointermove", move);
  addEventListener("pointerup", drop);
  addEventListener("pointercancel", drop);
}

export function initWires() {
  // click a wire to remove it
  $("#lines").addEventListener("click", async (e) => {
    const g = e.target.closest(".wire-g");
    if (!g) return;
    e.stopPropagation();
    const { slug, a, b } = g.dataset;
    try {
      await api("/api/hive", { action: "disconnect", slug, a, b });
      toast("conexión quitada");
    } catch (err) { toast(err.message, true); }
    refresh();
  });
}

const esc = (x) => String(x).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const bottom = (t) => { const r = worldBox(t); return { x: r.x, y: r.y + r.h / 2 + 1 }; };
const hang = (a, b) => {
  const sag = Math.min(44, 22 + Math.hypot(b.x - a.x, b.y - a.y) * 0.06);
  return `M${a.x},${a.y} C${a.x},${a.y + sag} ${b.x},${b.y + sag} ${b.x},${b.y}`;
};

// The wire between two cards: on the same row it hangs from bottom to bottom; if one is lower, it
// runs from the bottom edge of the upper one to the top edge of the other, through the gap between
// rows (so it never crosses over cards, which with 6 or 7 sessions already fill two or three rows).
function wirePath(ta, tb) {
  let a = worldBox(ta), b = worldBox(tb);
  if (a.y > b.y) [a, b] = [b, a];
  const aBottom = a.y + a.h / 2, bTop = b.y - b.h / 2;
  if (bTop - aBottom < 8) {
    const pa = { x: a.x, y: aBottom + 1 }, pb = { x: b.x, y: b.y + b.h / 2 + 1 };
    return { pa, pb, d: hang(pa, pb) };
  }
  const pa = { x: a.x, y: aBottom + 1 }, pb = { x: b.x, y: bTop - 1 };
  const k = Math.max(14, (pb.y - pa.y) / 2);
  return { pa, pb, d: `M${pa.x},${pa.y} C${pa.x},${pa.y + k} ${pb.x},${pb.y - k} ${pb.x},${pb.y}` };
}

export function drawLines() {
  const S = st.S;
  if (!S) return;
  const svg = $("#lines");
  const now = Date.now() / 1000;
  const nm = names();
  let html = "";
  // the wires between the sessions of each hive
  for (const h of S.hives) for (const [a, b] of h.wires || []) {
    const ta = cards.get(a), tb = cards.get(b);
    if (!ta || !tb || !ta.isConnected || !tb.isConnected) continue;
    const { pa, pb, d } = wirePath(ta, tb);
    html += `<g class="wire-g" data-slug="${esc(h.slug)}" data-a="${esc(a)}" data-b="${esc(b)}">` +
      `<title>«${esc(nm.get(a) || a.slice(0, 8))}» ⟷ «${esc(nm.get(b) || b.slice(0, 8))}» · pincha para quitar la conexión</title>` +
      `<path class="wire-halo" d="${d}"></path><path class="wire" d="${d}"></path><path class="wire-hit" d="${d}"></path>` +
      `<circle class="wire-end" cx="${pa.x}" cy="${pa.y}" r="4.5"></circle><circle class="wire-end" cx="${pb.x}" cy="${pb.y}" r="4.5"></circle></g>`;
  }
  // the wire being drawn right now
  if (st.wiring && cards.get(st.wiring.sid)) {
    const pa = bottom(cards.get(st.wiring.sid)), pb = st.wiring.pt;
    html += `<path class="wire-new" d="${hang(pa, pb)}"></path><circle class="wire-end" cx="${pb.x}" cy="${pb.y}" r="5"></circle>`;
  }
  // threads: the last message between each pair of sessions, from top edge to top edge
  const pairs = new Map();
  for (const h of S.hives) for (const m of h.messages) {
    if (!m.to || now - m.t > THREAD_LIFE || !cards.has(m.from) || !cards.has(m.to)) continue;
    pairs.set([m.from, m.to].sort().join("|"), m);
  }
  for (const m of pairs.values()) {
    const a = worldBox(cards.get(m.from)), b = worldBox(cards.get(m.to));
    const age = now - m.t;
    const op = Math.max(0.25, 1 - age / THREAD_LIFE);
    const dx = b.x - a.x;
    const curve = Math.min(46, Math.max(26, Math.hypot(dx, b.y - a.y) * 0.12));
    const ya = a.y - a.h / 2 - 2, yb = b.y - b.h / 2 - 2;
    const d = `M${a.x},${ya} C${a.x + dx * 0.2},${ya - curve} ${b.x - dx * 0.2},${yb - curve} ${b.x},${yb}`;
    html += `<path d="${d}" opacity="${op}" class="thread${age < 90 ? " fresh" : ""}"></path>`;
    html += `<circle cx="${a.x}" cy="${ya}" r="3" opacity="${op}"></circle><circle cx="${b.x}" cy="${yb}" r="5" opacity="${op}"></circle>`;
  }
  svg.innerHTML = html;
}
