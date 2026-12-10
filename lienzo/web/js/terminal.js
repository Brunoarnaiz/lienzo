// terminal.js — the terminal in the session view: `claude attach` over a WebSocket, drawn with xterm.js.
import { $, TOKEN, st } from "./base.js";

let term = null, fit = null, ws = null, ro = null;

// while the terminal is connected the page never reloads itself (it would cut off your typing)
export const terminalConnected = () => !!(ws && ws.readyState === 1);

export function closeTerm() {
  if (ro) { ro.disconnect(); ro = null; }
  if (ws) { ws.onclose = null; try { ws.close(); } catch (e) { /* already closed */ } ws = null; }
  if (term) { term.dispose(); term = null; }
  $("#term").innerHTML = "";
  $("#term-notice").hidden = true;
}

function termNotice(msg, resumable) {
  $("#term-notice-text").textContent = msg;
  $("#term-resume").hidden = !resumable;
  $("#term-notice").hidden = false;
}

export function connectTerm(sid, resume) {
  closeTerm();
  $("#term-cmd").textContent = "terminal";
  $("#term-status").textContent = "conectando…";
  term = new Terminal({
    fontFamily: '"IBM Plex Mono", "Ubuntu Mono", monospace', fontSize: 13, cursorBlink: true, scrollback: 5000,
    allowProposedApi: true, theme: { background: "#0b0b0b", foreground: "#f3f3f3", cursor: "#f5b83d", selectionBackground: "#5a4a20" },
  });
  fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  try { term.loadAddon(new Unicode11Addon.Unicode11Addon()); term.unicode.activeVersion = "11"; } catch (e) { /* no unicode11 */ }
  term.open($("#term"));
  try { fit.fit(); } catch (e) { /* no size yet */ }
  const q = new URLSearchParams({ id: sid, cols: term.cols, rows: term.rows });
  if (resume) q.set("resume", "1");
  ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/api/term?" + q, ["lienzo", "t." + TOKEN]);
  ws.binaryType = "arraybuffer";
  const enc = new TextEncoder();
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return term && term.write(new Uint8Array(ev.data));
    let m;
    try { m = JSON.parse(ev.data); } catch (e) { return; }
    if (m.t === "info") {
      if (m.cmd) { $("#term-cmd").textContent = "$ " + m.cmd; $("#term-status").textContent = "conectada"; term.focus(); }
      else term.write("\x1b[2m" + m.msg.replace(/\n/g, "\r\n") + "\x1b[0m\r\n");
    } else if (m.t === "error") {
      $("#term-status").textContent = "";
      termNotice(m.msg, m.resumable);
    } else if (m.t === "end") {
      $("#term-status").textContent = "desconectada";
      termNotice("La terminal se soltó (la sesión sigue en marcha en segundo plano).", false);
    }
  };
  ws.onclose = () => { if ($("#term-status").textContent === "conectada") $("#term-status").textContent = "desconectada"; };
  term.onData((d) => { if (ws && ws.readyState === 1) ws.send(enc.encode(d)); });
  term.onBinary((d) => { if (ws && ws.readyState === 1) ws.send(Uint8Array.from(d, (ch) => ch.charCodeAt(0) & 255)); });
  ro = new ResizeObserver(() => {
    try { fit.fit(); } catch (e) { return; }
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ t: "size", cols: term.cols, rows: term.rows }));
  });
  ro.observe($("#term"));
}

export function initTerminal() {
  $("#term-resume").onclick = () => { if (st.openDetail) connectTerm(st.openDetail, true); };
}
