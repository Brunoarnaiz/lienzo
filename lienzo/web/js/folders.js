// folders.js — picking folders without typing paths: the folder browser and the dialogs' pickers.
import { $, api, el, st, toast } from "./base.js";

// "Desktop › my_project" instead of /home/<user>/Desktop/my_project (same as folders.pretty)
export function pretty(path) {
  if (!path || !st.S) return path || "";
  const home = st.S.home, desk = st.S.desktop;
  if (path === home) return "Carpeta personal";
  if (path === desk) return "Escritorio";
  if (path.startsWith(desk + "/")) return "Escritorio › " + path.slice(desk.length + 1).split("/").join(" › ");
  if (path.startsWith(home + "/")) return path.slice(home.length + 1).split("/").join(" › ");
  return path;
}

// The browser: opens at `start` (or the Desktop) and resolves with the chosen folder, or null.
export function browseFolders(start) {
  const d = $("#dlg-folders"), list = $(".fb-list", d), err = $(".err", d);
  const create = $(".fb-new", d), inp = $("input", create);
  let current = null;
  const fail = (m) => { err.textContent = m; err.hidden = !m; };

  async function go(path) {
    fail("");
    let r;
    try { r = await api("/api/folders", { path }); }
    catch (e) { return fail(e.message); }
    current = r;
    const sc = $(".fb-shortcuts", d);
    sc.innerHTML = "";
    for (const a of r.shortcuts) {
      const b = el("button", a.path === r.path ? "active" : "", a.name);
      b.type = "button";
      b.onclick = () => go(a.path);
      sc.append(b);
    }
    const cr = $(".fb-crumbs", d);
    cr.innerHTML = "";
    r.crumbs.forEach((c, i) => {
      if (i) cr.append(el("span", "sep", "›"));
      const b = el("button", null, c.name);
      b.type = "button";
      b.onclick = () => go(c.path);
      cr.append(b);
    });
    list.innerHTML = "";
    if (r.up) {
      const li = el("li", "up");
      li.tabIndex = 0;
      li.append(el("span", "arrow", "↰"), el("span", "name", "Subir"));
      li.onclick = () => go(r.up);
      list.append(li);
    }
    for (const f of r.folders) {
      const li = el("li");
      li.tabIndex = 0;
      li.title = "Abrir «" + f.name + "»";
      li.append(el("span", "fb-icon"), el("span", "name", f.name));
      if (f.project) li.append(el("span", "tag", "proyecto"));
      li.append(el("span", "arrow", "›"));
      li.onclick = () => go(f.path);
      li.onkeydown = (e) => { if (e.key === "Enter") go(f.path); };
      list.append(li);
    }
    if (!r.folders.length) list.append(el("li", "empty", "Aquí no hay carpetas. Elige esta o crea una nueva."));
    if (r.more) list.append(el("li", "empty", "… y " + r.more + " más"));
    list.scrollTop = 0;
    $(".fb-choose", d).textContent = "Usar «" + r.name.split(" › ").pop() + "»";
  }

  return new Promise((resolve) => {
    const finish = (v) => { d.close(); resolve(v); };
    create.hidden = true;
    $(".fb-add", d).onclick = () => { create.hidden = false; inp.value = ""; inp.focus(); };
    $(".fb-new-cancel", d).onclick = () => { create.hidden = true; };
    const make = async () => {
      try {
        const r = await api("/api/folders/new", { parent: current.path, name: inp.value });
        create.hidden = true;
        toast("carpeta creada: " + r.name);
        go(r.path);
      } catch (e) { fail(e.message); }
    };
    $(".fb-create", d).onclick = make;
    inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); make(); } if (e.key === "Escape") { e.preventDefault(); create.hidden = true; } };
    $(".fb-cancel", d).onclick = () => finish(null);
    $(".fb-choose", d).onclick = () => finish(current && current.path);
    d.oncancel = (e) => { e.preventDefault(); finish(null); };
    d.showModal();
    go(start || st.S.desktop);
  });
}

// Each "Folder" field of a dialog: a hidden input with the path and its pretty name with "Change…"
export function setUpPickers(f, start) {
  for (const fp of f.querySelectorAll(".folder-picker")) {
    const inp = $("input", fp), nm = $(".fp-name", fp);
    const set = (path) => { inp.value = path; nm.textContent = pretty(path); nm.title = path; };
    set(start || st.S.desktop);
    $(".fp-change", fp).onclick = async () => {
      const path = await browseFolders(inp.value);
      if (path) set(path);
    };
  }
}
