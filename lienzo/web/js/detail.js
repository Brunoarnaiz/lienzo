// detail.js — one session full screen: its notes (editable), its messages and, on the right, its
// terminal.
import { $, STATE_TEXT, api, find, wiresOf, confirmTwice, el, painted, ago, names, st, toast } from "./base.js";
import { refresh } from "./main.js";
import { closable, closeSession, armed } from "./cards.js";
import { closeTerm, connectTerm } from "./terminal.js";

const detail = $("#detail");

export function openDetail(sid, push = true) {
  if (!st.S) return;
  const [h] = find(sid);
  if (!h) return;
  st.openDetail = sid;
  st.editing = false;
  painted.delete(detail);
  detail.hidden = false;
  if (push && location.pathname !== "/s/" + sid) history.pushState({ sid }, "", "/s/" + sid);
  paintDetail();
  connectTerm(sid, false);
}

export function closeDetail(back = true) {
  if (!st.openDetail) return;
  st.openDetail = null;
  detail.hidden = true;
  closeTerm();
  if (back && location.pathname.startsWith("/s/")) history.pushState({}, "", "/");
}

function meta(pairs) {
  const m = $("#detail-meta");
  m.innerHTML = "";
  for (const [k, v] of pairs) {
    const sp = el("span", null, k + " ");
    sp.append(el("code", null, v));
    m.append(sp);
  }
}

export function paintDetail() {
  const [h, s] = find(st.openDetail);
  if (!s) { closeDetail(); return toast("esa sesión ya no está en ninguna colmena"); }
  const nm = names();
  const ms = h.messages.filter((m) => m.from === s.id || m.to === s.id).reverse();
  const sig = JSON.stringify([h.slug, h.wires, s, ms.length, st.editing, armed(s.id)]);
  if (painted.get(detail) === sig) return;
  painted.set(detail, sig);
  const off = $("#close-session");
  off.hidden = !closable(s);
  off.classList.toggle("armed", armed(s.id));
  off.textContent = armed(s.id) ? "Pulsa otra vez: borrar de la lista" : (s.alive ? "Cerrar sesión" : "Borrar de la lista");
  off.title = s.alive ? "Como Ctrl+X en claude agents: la para (claude stop); otra vez antes de 3 s la borra de la lista" : "claude rm: la quita de la lista";
  $("#detail-dot").className = "state-dot " + s.state;
  $("#detail-name").textContent = s.name;
  $("#detail-state").textContent = STATE_TEXT[s.state] || s.state;
  $("#detail-hive").textContent = h.slug ? "⬡ " + h.name : "loose, no hive";
  $("#remove-from-hive").hidden = !h.slug;
  if (!st.editing) $("#edit-notes").hidden = !h.slug;
  const ul = $("#detail-messages");
  ul.innerHTML = "";
  if (!h.slug) {                               // loose on the board: no notes and no hive messages
    meta([["carpeta", s.cwd || "—"]]);
    $("#detail-md").innerHTML = MD.render("_Without a hive it has no notes and no wires. Drag it into a hive (or click its name in the sidebar) to give it both._\n\n" + (s.detail ? "**Latest:** " + s.detail : ""));
    $("#notes-path").textContent = "";
    ul.append(el("li", "empty", "Los mensajes solo se registran entre sesiones de una colmena."));
    return;
  }
  const peers = wiresOf(h, s.id).map((o) => nm.get(o) || o.slice(0, 8));
  meta([
    ["carpeta", s.cwd || "—"],
    ...(s.job ? [["job", s.job]] : []),
    ...(s.address ? [["dirección", s.address]] : []),
    ["notas", ago(s.notes_mtime) || "—"],
    ["habla con", (h.wires || []).length ? (peers.length ? peers.join(", ") : "nadie (sin conexiones)") : "toda la colmena"],
  ]);
  if (!st.editing) $("#detail-md").innerHTML = MD.render(s.notes || "_(empty notes)_");
  $("#notes-path").textContent = s.notes_path;
  if (!ms.length) ul.append(el("li", "empty", "Aún no ha hablado con nadie de la colmena."));
  for (const m of ms.slice(0, 40)) {
    const li = el("li");
    const who = el("div", "who");
    who.append(document.createTextNode((nm.get(m.from) || "?") + " → " + (nm.get(m.to) || m.recipient)), el("span", null, ago(m.t)));
    li.append(who, document.createTextNode(m.text));
    ul.append(li);
  }
}

function editMode(on) {
  st.editing = on;
  const [, s] = find(st.openDetail);
  $("#detail-md").hidden = on;
  $("#notes-text").hidden = !on;
  $("#edit-notes").hidden = on;
  $("#save-notes").hidden = !on;
  $("#cancel-edit").hidden = !on;
  if (on) { $("#notes-text").value = (s && s.notes) || ""; $("#notes-text").focus(); }
  painted.delete(detail);
  paintDetail();
}

export function initDetail() {
  $("#edit-notes").onclick = () => editMode(true);
  $("#cancel-edit").onclick = () => editMode(false);
  $("#save-notes").onclick = async () => {
    try {
      await api("/api/notes", { id: st.openDetail, text: $("#notes-text").value });
      const [, s] = find(st.openDetail);
      if (s) s.notes = $("#notes-text").value;
      editMode(false);
      toast("notas guardadas");
      refresh();
    } catch (e) { toast(e.message, true); }
  };
  $("#remove-from-hive").onclick = (e) => confirmTwice(e.currentTarget, "Sure? Click again", async () => {
    try {
      await api("/api/hive", { action: "remove", id: st.openDetail });
      toast("fuera de la colmena (sus notas se conservan en notes/loose)");
      closeDetail();
      refresh();
    } catch (err) { toast(err.message, true); }
  });
  $("#close-detail").onclick = () => closeDetail();
  $("#close-session").onclick = () => st.openDetail && closeSession(st.openDetail);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && st.openDetail && !st.editing && !(document.activeElement && document.activeElement.closest("#term"))) closeDetail();
  });
  addEventListener("popstate", () => {
    const m = location.pathname.match(/^\/s\/([0-9a-f-]+)/);
    if (m) openDetail(m[1], false); else closeDetail(false);
  });
}
