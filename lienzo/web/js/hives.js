// hives.js — the panel of each hive: moving it, renaming it, its menu, dropping sessions into it
// and its conversation.
import { $, CARD_H, CARD_W, GAP_X, GAP_Y, MAX_COLS, PAD, api, cardKey, closePops, confirmTwice, el, onBoard, painted, ago,
  panels, st, toast } from "./base.js";
import { sessionDialog } from "./dialogs.js";
import { refresh } from "./main.js";
import { takeOffBoard } from "./cards.js";
import { drawLines } from "./wires.js";
import { centerHive, toWorld, world, view } from "./view.js";

export function newPanel(h) {
  const p = el("section", "hive");
  p.dataset.slug = h.slug;
  const head = el("header", "hive-head");
  head.append(el("span", "hex"));
  const title = el("div", "hive-title");
  const h2 = el("h2");
  h2.title = "Doble clic para renombrar";
  title.append(h2, el("div", "path"));
  const plus = el("button", "btn dark mini", "+ sesión");
  plus.onclick = () => sessionDialog(p.dataset.slug);
  const menu = el("div", "hive-menu");
  const dots = el("button", "btn mini", "⋯");
  dots.title = "Más";
  dots.onclick = (e) => { e.stopPropagation(); hiveMenu(menu, p.dataset.slug); };
  menu.append(dots);
  head.append(title, plus, menu);
  const body = el("div", "hive-body");
  const chat = el("footer", "hive-chat");
  chat.append(el("h4", null, "Conversación"), el("ul"));
  const grip = el("span", "hive-grip");
  grip.title = "Arrastra para cambiar el tamaño de la colmena";
  p.append(head, body, chat, grip);

  h2.addEventListener("dblclick", () => rename(h2, p.dataset.slug));
  dragPanel(p, head);
  resizePanel(p, grip);
  // drop a session from the sidebar here (cards are dragged with the pointer: see cards.js)
  p.addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("text/x-session")) { e.preventDefault(); p.classList.add("over"); } });
  p.addEventListener("dragleave", () => p.classList.remove("over"));
  p.addEventListener("drop", async (e) => {
    p.classList.remove("over");
    const sid = e.dataTransfer.getData("text/x-session");
    if (!sid) return;
    e.preventDefault();
    e.stopPropagation();                       // don't let the board take it too
    const o = bodyOrigin(p), w = toWorld(e);
    await addToHive(p.dataset.slug, sid, { x: Math.max(0, w.x - o.x - CARD_W / 2), y: Math.max(0, w.y - o.y - 20) });
  });
  world.append(p);
  panels.set(h.slug, p);
  return p;
}

function dragPanel(p, handle) {
  handle.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 || ev.target.closest("button, input, [contenteditable=true]")) return;
    ev.preventDefault();
    const x0 = parseFloat(p.style.left), y0 = parseFloat(p.style.top), cx = ev.clientX, cy = ev.clientY;
    handle.setPointerCapture(ev.pointerId);
    p.classList.add("dragging");              // so a new state doesn't snap it back halfway
    const move = (e) => {
      p.style.left = x0 + (e.clientX - cx) / view.z + "px";
      p.style.top = y0 + (e.clientY - cy) / view.z + "px";
      drawLines();
    };
    const drop = () => {
      handle.removeEventListener("pointermove", move);
      p.classList.remove("dragging");
      saveHive(p, { x: parseFloat(p.style.left), y: parseFloat(p.style.top) });
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", drop, { once: true });
    handle.addEventListener("pointercancel", drop, { once: true });
  });
}

// the hive's spot and size, in st.S.layout and on the server (the server keeps the size if it isn't sent)
function saveHive(p, changes) {
  const slug = p.dataset.slug;
  const pos = Object.assign({ x: parseFloat(p.style.left) || 0, y: parseFloat(p.style.top) || 0 }, st.S.layout[slug], changes);
  st.S.layout[slug] = pos;
  api("/api/layout", { pos: { [slug]: pos } }).catch((e) => toast(e.message, true));
}

// ── where the cards go inside a hive ────────────────────────────────────
// The body of a hive is a free area: each card at its x, y (cardKey in the layout). The hive is as
// big as you made it (dragging its corner), and never smaller than what it holds.

// top-left corner of a hive's body, in board coordinates
export function bodyOrigin(p) {
  const body = $(".hive-body", p);
  return { x: parseFloat(p.style.left) + p.clientLeft + body.offsetLeft, y: parseFloat(p.style.top) + p.clientTop + body.offsetTop };
}

const EMPTY_W = CARD_W + 2 * PAD, EMPTY_H = 150;

// the smallest the body can be: room for every card in it (plus the padding)
function contentSize(body) {
  let w = EMPTY_W, h = EMPTY_H;
  for (const t of body.querySelectorAll(":scope > .card")) {
    w = Math.max(w, (parseFloat(t.style.left) || 0) + CARD_W + PAD);
    h = Math.max(h, (parseFloat(t.style.top) || 0) + CARD_H + PAD);
  }
  return { w, h };
}

export function fitBody(p) {
  if (p.matches(".resizing")) return;
  const body = $(".hive-body", p), saved = st.S.layout[p.dataset.slug] || {}, min = contentSize(body);
  const w = Math.round(Math.max(min.w, saved.w || 0)), h = Math.round(Math.max(min.h, saved.h || 0));
  if (body.style.width !== w + "px") body.style.width = w + "px";
  if (body.style.height !== h + "px") body.style.height = h + "px";
}

// cards with no spot yet take the first free slot of the grid, and the spot is saved
export function placeCards(p, n, fresh) {
  if (!fresh.length) return;
  const body = $(".hive-body", p), saved = (st.S.layout[p.dataset.slug] || {}).w;
  const cols = saved ? Math.max(1, Math.floor((saved - 2 * PAD + GAP_X) / (CARD_W + GAP_X))) : Math.max(1, Math.min(MAX_COLS, n));
  const taken = [...body.querySelectorAll(":scope > .card")].filter((t) => !fresh.includes(t))
    .map((t) => ({ x: parseFloat(t.style.left) || 0, y: parseFloat(t.style.top) || 0 }));
  const put = {};
  for (const t of fresh) {
    for (let i = 0; ; i++) {
      const x = PAD + (i % cols) * (CARD_W + GAP_X), y = PAD + Math.floor(i / cols) * (CARD_H + GAP_Y);
      if (taken.some((o) => Math.abs(o.x - x) < CARD_W && Math.abs(o.y - y) < CARD_H)) continue;
      taken.push({ x, y });
      t.style.left = x + "px";
      t.style.top = y + "px";
      put[cardKey(t.dataset.sid)] = st.S.layout[cardKey(t.dataset.sid)] = { x, y };
      break;
    }
  }
  api("/api/layout", { pos: put }).catch(() => {});
}

function resizePanel(p, grip) {
  grip.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopPropagation();
    const body = $(".hive-body", p), min = contentSize(body);
    const w0 = body.offsetWidth, h0 = body.offsetHeight, cx = ev.clientX, cy = ev.clientY;
    grip.setPointerCapture(ev.pointerId);
    p.classList.add("resizing");
    const move = (e) => {
      body.style.width = Math.round(Math.max(min.w, w0 + (e.clientX - cx) / view.z)) + "px";
      body.style.height = Math.round(Math.max(min.h, h0 + (e.clientY - cy) / view.z)) + "px";
      drawLines();
    };
    const drop = () => {
      grip.removeEventListener("pointermove", move);
      p.classList.remove("resizing");
      saveHive(p, { w: body.offsetWidth, h: body.offsetHeight });
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", drop, { once: true });
    grip.addEventListener("pointercancel", drop, { once: true });
  });
}

function rename(h2, slug) {
  const before = h2.textContent;
  h2.contentEditable = "true";
  h2.focus();
  document.getSelection().selectAllChildren(h2);
  const done = async (save) => {
    h2.contentEditable = "false";
    const name = h2.textContent.trim();
    if (!save || !name || name === before) { h2.textContent = before; return; }
    try { await api("/api/hive", { action: "rename", slug, name }); refresh(); }
    catch (e) { h2.textContent = before; toast(e.message, true); }
  };
  h2.onkeydown = (e) => {
    if (e.key === "Enter") { e.preventDefault(); h2.onblur = null; done(true); }
    if (e.key === "Escape") { h2.onblur = null; done(false); }
  };
  h2.onblur = () => done(true);
}

function hiveMenu(menu, slug) {
  closePops();
  const h = st.S.hives.find((x) => x.slug === slug);
  const pop = el("div", "pop");
  const center = el("button", null, "Centrar en pantalla");
  center.onclick = () => { closePops(); centerHive(slug); };
  const copy = el("button", null, "Copiar «/hive " + slug + "»");
  copy.onclick = () => { navigator.clipboard.writeText("/hive " + slug); toast("copiado: pégalo en cualquier sesión de Claude"); closePops(); };
  const del = el("button", "danger", "Mover a la papelera");
  del.onclick = (e) => {
    e.stopPropagation();
    confirmTwice(del, "¿Seguro? Pulsa otra vez", async () => {
      closePops();
      try {
        const r = await api("/api/hive", { action: "delete", slug });
        toast("«" + h.name + "» movida a la papelera" + (r.trash ? ": " + r.trash : ""));
        refresh();
      } catch (err) { toast(err.message, true); }
    });
  };
  pop.append(center, copy, del);
  menu.append(pop);
}

// into a hive, at `pos` inside it (or in the first free slot)
export async function addToHive(slug, sid, pos = null) {
  try {
    await api("/api/hive", { action: "add", slug, id: sid });
    if (pos) {
      pos = { x: Math.round(pos.x), y: Math.round(pos.y) };
      st.S.layout[cardKey(sid)] = pos;
      await api("/api/layout", { pos: { [cardKey(sid)]: pos } });
    } else if (st.S.layout[cardKey(sid)]) {
      delete st.S.layout[cardKey(sid)];
      await api("/api/layout", { delete: [cardKey(sid)] });
    }
    if (onBoard(sid)) await takeOffBoard(sid);
    toast("sesión añadida");
    refresh();
  } catch (e) { toast(e.message, true); }
}

// hives without a spot go to the right of the ones that have one, and the spot is saved
export function placeNew(list) {
  if (!list.length) return;
  const pos = {};
  for (const p of list) {
    let x = 380;
    const y = 40;
    for (const q of panels.values()) {
      if (q === p || !q.style.left) continue;
      x = Math.max(x, parseFloat(q.style.left) + q.offsetWidth + 48);
    }
    p.style.left = x + "px";
    p.style.top = y + "px";
    pos[p.dataset.slug] = { x, y };
    st.S.layout[p.dataset.slug] = pos[p.dataset.slug];
  }
  api("/api/layout", { pos }).catch(() => {});
}

export function paintChat(p, h, nm) {
  const ul = $(".hive-chat ul", p);
  const ms = h.messages.slice(-5).reverse();
  const sig = JSON.stringify(ms.map((m) => [m.t, ago(m.t)])) + nm.size;
  if (painted.get(ul) === sig) return;
  painted.set(ul, sig);
  $(".hive-chat", p).hidden = !ms.length;
  ul.innerHTML = "";
  for (const m of ms) {
    const li = el("li");
    const who = el("span", "who");
    who.append(document.createTextNode(nm.get(m.from) || "?"), el("i", null, " → "), document.createTextNode(nm.get(m.to) || m.recipient));
    li.append(who, el("span", "txt", m.text), el("span", "when", ago(m.t)));
    ul.append(li);
  }
}
