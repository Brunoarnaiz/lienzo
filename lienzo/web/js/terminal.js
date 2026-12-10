// terminal.js — the terminal in the session view: `claude attach` over a WebSocket, drawn with xterm.js.
import { $, TOKEN, st } from "./base.js";

let term = null, fit = null, ws = null, ro = null;
let gen = 0;               // each connectTerm/closeTerm bumps it: a connect still waiting for the font gives up
const FONT = '"IBM Plex Mono", "Ubuntu Mono", monospace', FONT_SIZE = 13;

// while the terminal is connected the page never reloads itself (it would cut off your typing)
export const terminalConnected = () => !!(ws && ws.readyState === 1);

export function closeTerm() {
  gen++;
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

export async function connectTerm(sid, resume) {
  closeTerm();
  const mine = gen;
  $("#term-cmd").textContent = "terminal";
  $("#term-status").textContent = "conectando…";
  // xterm measures the cell once, when it opens: with the fallback font the columns come out wrong
  try { await document.fonts.load(FONT_SIZE + "px " + FONT.split(",")[0]); } catch (e) { /* no font: the fallback */ }
  if (mine !== gen) return;
  term = new Terminal({
    fontFamily: FONT, fontSize: FONT_SIZE, cursorBlink: true, scrollback: 5000,
    allowProposedApi: true, theme: { background: "#0b0b0b", foreground: "#f3f3f3", cursor: "#f5b83d", selectionBackground: "#5a4a20" },
  });
  fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  try { term.loadAddon(new Unicode11Addon.Unicode11Addon()); term.unicode.activeVersion = "11"; } catch (e) { /* no unicode11 */ }
  term.open($("#term"));
  // WebGL draws box-drawing and block characters itself (the Claude Code logo, its frames): the DOM
  // renderer takes them from the font, and IBM Plex Mono lacks the block ones, so they came out in
  // strips. Without WebGL, or if the GPU drops the context, xterm goes back to the DOM renderer.
  try {
    const gl = new WebglAddon.WebglAddon();
    gl.onContextLoss(() => gl.dispose());
    term.loadAddon(gl);
  } catch (e) { /* no WebGL: the DOM renderer */ }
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
