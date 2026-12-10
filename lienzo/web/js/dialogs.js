// dialogs.js — "+ Hive" and "+ session".
import { $, api, st, toast } from "./base.js";
import { setUpPickers } from "./folders.js";
import { refresh } from "./main.js";
import { centerHive } from "./view.js";

function dialog(d, onSubmit, folder) {
  const f = $("form", d), err = $(".err", f);
  err.hidden = true;
  f.reset();
  setUpPickers(f, folder);
  // Cancelar es type="button": así Intro envía con Crear/Lanzar (el botón de envío por defecto)
  $(".dlg-cancel", f).onclick = () => d.close();
  f.onsubmit = async (e) => {
    e.preventDefault();
    const btn = $('button[value="ok"]', f);
    btn.disabled = true;
    err.hidden = true;
    try { await onSubmit(Object.fromEntries(new FormData(f))); d.close(); f.reset(); refresh(); }
    catch (x) { err.textContent = x.message; err.hidden = false; }
    finally { btn.disabled = false; }
  };
  d.showModal();
}

export function sessionDialog(slug) {
  const h = st.S.hives.find((x) => x.slug === slug);
  const d = $("#dlg-session");
  $(".dlg-hive-name", d).textContent = "«" + h.name + "»";
  // defaults to its hive's folder (which is the Desktop unless another one was picked)
  dialog(d, async (v) => {
    toast("lanzando «" + v.name + "»…");
    const r = await api("/api/launch", { hive: slug, name: v.name, folder: v.folder, task: v.task, model: v.model, permissions: v.permissions });
    toast("«" + r.name + "» en marcha en segundo plano · job " + r.job);
  }, h.folder_abs || st.S.desktop);
}

export function initDialogs() {
  $("#btn-hive").onclick = () => dialog($("#dlg-hive"), async (v) => {
    const r = await api("/api/hive", { action: "create", name: v.name, folder: v.folder });
    toast("colmena «" + v.name + "» creada");
    setTimeout(() => centerHive(r.slug), 600);
  }, st.S && st.S.desktop);
}
