// hives.js — the panel of each hive: moving it, renaming it, its menu, dropping sessions into it
// and its conversation.
import { $, api, closePops, confirmTwice, el, onBoard, painted, ago, panels, st, toast } from "./base.js";
import { sessionDialog } from "./dialogs.js";
import { refresh } from "./main.js";
import { takeOffBoard } from "./cards.js";
import { drawLines } from "./wires.js";
import { centerHive, world, view } from "./view.js";

export function newPanel(h) {
  const p = el("section", "hive");
  p.dataset.slug = h.slug;
  const head = el("header", "hive-head");
  head.append(el("span", "hex"));
  const title = el("div", "hive-title");
  const h2 = el("h2");
  h2.title = "Double-click to rename";
  title.append(h2, el("div", "path"));
  const plus = el("button", "btn dark mini", "+ session");
  plus.onclick = () => sessionDialog(p.dataset.slug);
  const menu = el("div", "hive-menu");
  const dots = el("button", "btn mini", "⋯");
  dots.title = "More";
  dots.onclick = (e) => { e.stopPropagation(); hiveMenu(menu, p.dataset.slug); };
  menu.append(dots);
  head.append(title, plus, menu);
  const body = el("div", "hive-body");
  const chat = el("footer", "hive-chat");
  chat.append(el("h4", null, "Conversation"), el("ul"));
  p.append(head, body, chat);

  h2.addEventListener("dblclick", () => rename(h2, p.dataset.slug));
  dragPanel(p, head);
  // drop a session here (from the sidebar, the board or another hive)
  p.addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("text/x-session")) { e.preventDefault(); p.classList.add("over"); } });
  p.addEventListener("dragleave", () => p.classList.remove("over"));
  p.addEventListener("drop", async (e) => {
    p.classList.remove("over");
    const sid = e.dataTransfer.getData("text/x-session");
    if (!sid) return;
    e.preventDefault();
    e.stopPropagation();                       // don't let the board take it too
    if (st.drag && st.drag.from === p.dataset.slug) return;     // dropped on its own hive
    await addToHive(p.dataset.slug, sid);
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
      const pos = { x: parseFloat(p.style.left), y: parseFloat(p.style.top) };
      st.S.layout[p.dataset.slug] = pos;
      api("/api/layout", { pos: { [p.dataset.slug]: pos } }).catch((e) => toast(e.message, true));
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", drop, { once: true });
    handle.addEventListener("pointercancel", drop, { once: true });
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
  const center = el("button", null, "Center on screen");
  center.onclick = () => { closePops(); centerHive(slug); };
  const copy = el("button", null, "Copy “/hive " + slug + "”");
  copy.onclick = () => { navigator.clipboard.writeText("/hive " + slug); toast("copied: paste it into any Claude session"); closePops(); };
  const del = el("button", "danger", "Move to trash");
  del.onclick = (e) => {
    e.stopPropagation();
    confirmTwice(del, "Sure? Click again", async () => {
      closePops();
      try {
        const r = await api("/api/hive", { action: "delete", slug });
        toast("“" + h.name + "” moved to the trash" + (r.trash ? ": " + r.trash : ""));
        refresh();
      } catch (err) { toast(err.message, true); }
    });
  };
  pop.append(center, copy, del);
  menu.append(pop);
}

export async function addToHive(slug, sid) {
  try {
    await api("/api/hive", { action: "add", slug, id: sid });
    if (onBoard(sid)) await takeOffBoard(sid);
    toast("session added");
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
