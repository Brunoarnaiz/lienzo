// view.js — the board: pan by dragging, ctrl+wheel to zoom, and centering on things.
import { $, closePops, panels, cards } from "./base.js";

export const board = $("#board"), world = $("#world");
export const view = Object.assign({ x: 0, y: 0, z: 1 }, JSON.parse(localStorage.getItem("lienzo-v2-view") || "{}"));

// While panning or zooming the board moves as one bitmap (smooth); 150 ms after it stops, that is
// dropped and the browser repaints text at its real size, sharp at any zoom.
let stillT = null;
export function applyView(save = true) {
  world.classList.add("moving");
  clearTimeout(stillT);
  stillT = setTimeout(() => world.classList.remove("moving"), 150);
  // whole-pixel offsets: half pixels blur the text too
  world.style.transform = `translate(${Math.round(view.x)}px, ${Math.round(view.y)}px) scale(${view.z})`;
  board.style.setProperty("--px", view.x + "px");
  board.style.setProperty("--py", view.y + "px");
  board.style.setProperty("--gs", 28 * view.z + "px");
  if (save) localStorage.setItem("lienzo-v2-view", JSON.stringify(view));
}

function zoomAt(f, cx, cy) {
  const z = Math.min(2, Math.max(0.3, view.z * f));
  view.x = cx - (cx - view.x) * (z / view.z);
  view.y = cy - (cy - view.y) * (z / view.z);
  view.z = z;
  applyView();
}

// from screen to board coordinates (the ones inside #world)
export function toWorld(e) { return { x: (e.clientX - view.x) / view.z, y: (e.clientY - view.y) / view.z }; }

export function worldBox(t) {
  const r = t.getBoundingClientRect();
  return { x: (r.left + r.width / 2 - view.x) / view.z, y: (r.top + r.height / 2 - view.y) / view.z, w: r.width / view.z, h: r.height / view.z };
}

const flash = (e) => e.animate([{ boxShadow: "0 0 0 10px rgba(245,184,61,.6)" }, { boxShadow: "0 0 0 0 rgba(245,184,61,0)" }], 900);

export function centerHive(slug) {
  const p = panels.get(slug);
  if (!p) return;
  const left = $(".sidebar").getBoundingClientRect().right;
  const width = innerWidth - left;
  const x = parseFloat(p.style.left), y = parseFloat(p.style.top);
  view.x = left + Math.max(24, (width - p.offsetWidth * view.z) / 2) - x * view.z;
  view.y = Math.max(24, (innerHeight - p.offsetHeight * view.z) / 2) - y * view.z;
  applyView();
  flash(p);
}

export function centerCard(sid) {
  const t = cards.get(sid);
  if (!t) return;
  const left = $(".sidebar").getBoundingClientRect().right;
  const r = t.getBoundingClientRect();
  view.x += left + (innerWidth - left) / 2 - (r.left + r.width / 2);
  view.y += innerHeight / 2 - (r.top + r.height / 2);
  applyView();
  flash(t);
}

export function initView() {
  board.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 || (ev.target !== board && ev.target !== world && ev.target.id !== "lines")) return;
    closePops();
    const x0 = ev.clientX - view.x, y0 = ev.clientY - view.y;
    board.classList.add("moving");
    board.setPointerCapture(ev.pointerId);
    const move = (e) => { view.x = e.clientX - x0; view.y = e.clientY - y0; applyView(false); };
    const drop = () => {
      board.classList.remove("moving");
      board.removeEventListener("pointermove", move);
      applyView();
    };
    board.addEventListener("pointermove", move);
    board.addEventListener("pointerup", drop, { once: true });
    board.addEventListener("pointercancel", drop, { once: true });
  });

  board.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    if (ev.ctrlKey || ev.metaKey) return zoomAt(Math.exp(-ev.deltaY * 0.0022), ev.clientX, ev.clientY);
    view.x -= ev.deltaX;
    view.y -= ev.deltaY;
    applyView();
  }, { passive: false });

  $("#zoom-in").onclick = () => zoomAt(1.2, innerWidth / 2, innerHeight / 2);
  $("#zoom-out").onclick = () => zoomAt(1 / 1.2, innerWidth / 2, innerHeight / 2);
  $("#zoom-reset").onclick = () => { Object.assign(view, { x: 0, y: 0, z: 1 }); applyView(); };
  applyView(false);
}
