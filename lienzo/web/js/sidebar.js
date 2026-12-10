// sidebar.js — the sidebar: the summary, the list of hives and the loose sessions.
import { $, closePops, el, onBoard, painted, st } from "./base.js";
import { addToHive } from "./hives.js";
import { putOnBoard } from "./cards.js";
import { centerHive, centerCard, board, view } from "./view.js";

const plural = (n, one, many) => n + " " + (n === 1 ? one : many);

export function paintSidebar() {
  const S = st.S;
  const all = S.hives.flatMap((h) => h.sessions);
  const working = all.filter((s) => s.state === "working").length;
  const needYou = all.filter((s) => s.state === "needs-you").length;
  $("#summary").textContent = `${plural(S.hives.length, "colmena", "colmenas")} · ${plural(all.length, "sesión", "sesiones")} · ${working} trabajando` +
    (needYou ? ` · ${needYou} te necesita${needYou === 1 ? "" : "n"}` : "");
  $("#data-dir").textContent = "datos en " + S.data;

  const lh = $("#hive-list");
  const fh = JSON.stringify(S.hives.map((h) => [h.slug, h.name, h.sessions.map((s) => s.state)]));
  if (painted.get(lh) !== fh) {
    painted.set(lh, fh);
    lh.innerHTML = "";
    if (!S.hives.length) lh.append(el("li", "empty", "Aún no hay ninguna. Crea una con «+ Colmena»."));
    for (const h of S.hives) {
      const li = el("li");
      const dots = el("span", "dots");
      h.sessions.slice(0, 8).forEach((s) => dots.append(el("span", "state-dot " + s.state)));
      li.append(el("span", "hex"), el("span", "name", h.name), dots, el("span", "meta", String(h.sessions.length)));
      li.onclick = () => centerHive(h.slug);
      lh.append(li);
    }
  }

  const ll = $("#loose-list");
  const fl = JSON.stringify(S.loose.map((s) => [s.id, s.name, s.state, onBoard(s.id)])) + S.hives.length;
  if (painted.get(ll) !== fl) {
    painted.set(ll, fl);
    ll.innerHTML = "";
    if (!S.loose.length) ll.append(el("li", "empty", "Todas tus sesiones de Claude están en una colmena."));
    for (const s of S.loose) {
      const li = el("li");
      li.draggable = true;
      li.title = s.cwd + " — arrástrala a una colmena o al lienzo, o pincha para elegir";
      li.append(el("span", "state-dot " + s.state), el("span", "name", s.name),
        el("span", "meta", (onBoard(s.id) ? "en el lienzo · " : "") + (s.kind === "job" ? "segundo plano" : "terminal")));
      li.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/x-session", s.id); e.dataTransfer.effectAllowed = "copyMove"; });
      li.onclick = (e) => { e.stopPropagation(); chooseHive(li, s); };
      ll.append(li);
    }
  }
}

function chooseHive(li, s) {
  closePops();
  const pop = el("div", "pop");
  const r = li.getBoundingClientRect();
  Object.assign(pop.style, { position: "fixed", left: r.right + 8 + "px", top: r.top + "px", zIndex: 70 });
  pop.append(el("div", "pop-title", "Mover «" + s.name + "» a…"));
  const boardB = el("button", null, onBoard(s.id) ? "◻ Verla en el lienzo" : "◻ El lienzo, sin colmena");
  boardB.onclick = () => {
    closePops();
    if (onBoard(s.id)) return centerCard(s.id);
    const rb = board.getBoundingClientRect();
    putOnBoard(s.id, null, (rb.width / 2 - view.x) / view.z - 170, (rb.height / 3 - view.y) / view.z);
  };
  pop.append(boardB);
  for (const h of st.S.hives) {
    const b = el("button", null, "⬡ " + h.name);
    b.onclick = () => { closePops(); addToHive(h.slug, s.id); };
    pop.append(b);
  }
  document.body.append(pop);
}
