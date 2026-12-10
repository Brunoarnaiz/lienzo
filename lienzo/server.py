"""Lienzo's server: the page, the state, a few writes and the terminal. 127.0.0.1 only.

  GET  /                  the page (lienzo/web/index.html, with the token inside)
  GET  /web/<file>        css, js, icon and xterm.js
  GET  /api/state         hives, their sessions with their notes and messages, and the loose sessions
  GET  /api/events        the same, as Server-Sent Events: one event every time something changes
                          (the watcher looks at Claude's and Lienzo's files every half second)
  POST /api/hive          {action: create|rename|delete|add|remove|connect|disconnect, ...}
  POST /api/launch        {hive, name, folder?, task?, model?, permissions?}: claude --bg
  POST /api/notes         {id, text}: saves a session's notes
  POST /api/close         {id, delete?}: closes a background session like Ctrl+X in claude agents
                          (claude stop; with delete, also claude rm and out of the hive)
  POST /api/layout        {pos: {<hive>|s:<session>: {x, y}}, delete?}: where each hive is (and each
                          loose session taken out onto the board)
  POST /api/folders       {path?, hidden?}: the folder picker (the Desktop by default)
  POST /api/folders/new   {parent, name}: creates a folder from the picker
  GET  /api/term?id=…     WebSocket: a session's terminal (terminal.py)

Security: any website open in your browser can send requests to localhost, and the terminal is
typing into your sessions. So everything that writes (and the terminal) requires a local Host
(against DNS rebinding), an Origin from this same server and a token made up at start and only
present inside the page this server serves (header X-Lienzo; on the WebSocket, as the subprotocol
“t.<token>”). Closing (/api/close) only works for background sessions, never for one in a regular
terminal, and goes through the same three checks.
"""
import glob
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, config, folders, hives, launch, sessions, store, terminal


def _token():
    """The token the page sends with every write. It is kept (readable only by you) so that an open
    tab keeps working when Lienzo restarts: before, every start brought a new one and the old tab
    got “request not allowed”."""
    path = os.path.join(config.DATA, "token")
    try:
        with open(path, encoding="utf-8") as fh:
            t = fh.read().strip()
        if len(t) >= 24 and (os.stat(path).st_mode & 0o077) == 0:
            return t
    except OSError:
        pass
    t = secrets.token_urlsafe(24)
    try:
        os.makedirs(config.DATA, exist_ok=True)
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(t + "\n")
        os.replace(tmp, path)
    except OSError:
        pass                                    # no disk: it is only valid for this run
    return t


TOKEN = _token()
BODY_MAX = 300 * 1024
WATCH_EVERY = 0.5         # how often the watcher looks for changes
REFRESH = 30.0            # and, even if nothing changed, how often it recomputes (just in case)
HEARTBEAT = 15.0          # a comment on /api/events when there is nothing new: so a dropped connection shows
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".html": "text/html; charset=utf-8",
         ".webmanifest": "application/manifest+json"}


def fingerprint():
    """What changes when something the board draws changes: date, size and inode of Claude's files
    (live sessions and jobs) and of Lienzo's (hives, notes, messages, layout), and which processes
    are still alive. Looking at it costs a few stat calls; recomputing the state costs more."""
    pats = (os.path.join(config.CLAUDE, "sessions", "*.json"), os.path.join(config.CLAUDE, "jobs", "*", "state.json"),
            os.path.join(config.HIVES, "*", "hive.json"), os.path.join(config.HIVES, "*", "messages.jsonl"),
            os.path.join(config.HIVES, "*", "notes", "*.md"))
    out: list[tuple] = []
    for pat in pats:
        for path in glob.glob(pat):
            try:
                st = os.stat(path)
            except OSError:
                continue
            out.append((path, st.st_mtime_ns, st.st_size, st.st_ino))
    try:
        st = os.stat(config.LAYOUT)
        out.append((config.LAYOUT, st.st_mtime_ns, st.st_size, st.st_ino))
    except OSError:
        pass
    for path in glob.glob(os.path.join(config.CLAUDE, "sessions", "*.json")):     # <pid>.json
        pid = os.path.basename(path)[:-5]
        out.append(("pid", pid, sessions.alive(pid) if pid.isdigit() else False))
    out.sort()
    return hash(tuple(out))


class State:
    """The state the board draws, computed only when something changes (fingerprint). `ver` goes up
    every time it really changes; /api/events waits for it to go up."""

    def __init__(self):
        self.cond = threading.Condition()
        self.body, self.ver, self.fingerprint, self.when = None, 0, None, 0.0
        self.wake = threading.Event()

    def invalidate(self):
        with self.cond:
            self.fingerprint = None
        self.wake.set()

    def get(self):
        h = fingerprint()
        with self.cond:
            if self.body is not None and h == self.fingerprint and time.time() - self.when < REFRESH:
                return self.body
        st = hives.board_state()
        st.update(version=VERSION, layout=store.layout(), data=config.tilde(config.DATA), home=config.HOME,
                  desktop=config.DESKTOP)
        body = json.dumps(st, ensure_ascii=False).encode("utf-8")
        with self.cond:
            if body != self.body:
                self.body, self.ver = body, self.ver + 1
                self.cond.notify_all()
            self.fingerprint, self.when = h, time.time()
            return self.body

    def wait(self, ver, timeout):
        """The state as soon as its version is not `ver` (or after `timeout`): (body, ver)."""
        with self.cond:
            self.cond.wait_for(lambda: self.ver != ver, timeout)
            return self.body, self.ver


STATE = State()
_watcher = None


def start_watcher():
    """The thread that checks every half second whether something changed (or right away, after a write)."""
    global _watcher
    if _watcher and _watcher.is_alive():
        return

    def loop():
        while True:
            try:
                STATE.get()
            except Exception:                         # noqa: BLE001 — the watcher must not die
                time.sleep(2)
            STATE.wake.wait(WATCH_EVERY)
            STATE.wake.clear()

    _watcher = threading.Thread(target=loop, name="watcher", daemon=True)
    _watcher.start()


def upgrade():
    """On start: the data folder, the hives and the layout in the current format; and each hive's
    settings rewritten (they carry the hook's path, which changes if Lienzo moves)."""
    try:
        store.migrate_data(force=True)
    except OSError:
        pass
    for c in hives.list_hives():
        try:
            raw = store.read_json(os.path.join(hives.hive_dir(c["slug"]), "hive.json")) or {}
            if raw.get("format") != store.HIVE_FORMAT:
                with store.lock():
                    current = hives.load(c["slug"])
                    if current:
                        hives.save(current)
            hives.write_settings(c["slug"])
        except (OSError, ValueError):
            continue
    try:
        store.save_layout()
    except (OSError, ValueError):
        pass


def _txt(body: dict, k: str) -> str:
    v = body.get(k)
    return v if isinstance(v, str) else ""


def hive_action(b):
    a = b.get("action")
    if a == "create":
        c = hives.create(b.get("name"), b.get("folder") or None)
        return {"ok": True, "slug": c["slug"]}
    if a == "rename":
        hives.rename(b.get("slug"), b.get("name"))
        return {"ok": True}
    if a == "delete":
        return hives.delete(b.get("slug"))
    if a == "add":
        hives.add(b.get("slug"), b.get("id"))
        return {"ok": True}
    if a == "remove":
        return hives.remove(b.get("id"))
    if a == "connect":
        return hives.connect(b.get("slug"), b.get("a"), b.get("b"))
    if a == "disconnect":
        return hives.disconnect(b.get("slug"), b.get("a"), b.get("b"))
    raise ValueError("acción desconocida: %r" % a)


class Handler(BaseHTTPRequestHandler):
    server_version = "lienzo-v2"

    def log_message(self, fmt, *args):
        pass

    def _host_ok(self):
        return (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower() in LOCAL_HOSTS

    def _origin_ok(self):
        port = getattr(self.server, "server_port", 0)
        return self.headers.get("Origin") in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port)

    def _send(self, code, body, ctype, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        return self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"host not allowed", "text/plain; charset=utf-8")
        path = urllib.parse.unquote(self.path.split("?", 1)[0])
        if path in ("/", "/index.html") or path.startswith("/s/"):     # /s/<id>: a session's view
            with open(os.path.join(config.WEB, "index.html"), "rb") as fh:
                page = fh.read().replace(b"__LIENZO_TOKEN__", TOKEN.encode())
            return self._send(200, page, "text/html; charset=utf-8")
        if path.startswith("/web/"):
            rel = os.path.normpath(path[5:])
            full = os.path.join(config.WEB, rel)
            ext = os.path.splitext(rel)[1]
            if rel.startswith("..") or os.path.isabs(rel) or ext not in TYPES or not os.path.isfile(full):
                return self._send(404, b"not found", "text/plain; charset=utf-8")
            with open(full, "rb") as fh:
                return self._send(200, fh.read(), TYPES[ext], cache="no-cache")
        if path == "/api/state":
            try:
                body = STATE.get()
            except Exception as exc:                  # noqa: BLE001
                return self._json(500, {"error": repr(exc)})
            try:
                return self._send(200, body, "application/json; charset=utf-8")
            except OSError:
                return None                           # the tab went away mid-answer
        if path == "/api/events":
            return self._events()
        if path == "/api/term":
            return self._term()
        return self._send(404, b"not found", "text/plain; charset=utf-8")

    def _events(self):
        """Server-Sent Events: the whole state every time it changes. The page draws it when it arrives."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.close_connection = True
        try:
            body, ver = STATE.get(), STATE.ver
            self.wfile.write(b"retry: 2000\ndata: " + body + b"\n\n")
            self.wfile.flush()
            while True:
                body, new = STATE.wait(ver, HEARTBEAT)
                self.wfile.write((b"data: " + body + b"\n\n") if new != ver else b": heartbeat\n\n")
                self.wfile.flush()
                ver = new
        except (OSError, ValueError):
            pass                                      # the tab was closed

    def _term(self):
        protos = [p.strip() for p in (self.headers.get("Sec-WebSocket-Protocol") or "").split(",")]
        token = next((p[2:] for p in protos if p.startswith("t.")), "")
        if not self._origin_ok() or not secrets.compare_digest(token, TOKEN):
            return self._send(403, b"request not allowed", "text/plain; charset=utf-8")
        key = self.headers.get("Sec-WebSocket-Key")
        if (self.headers.get("Upgrade") or "").lower() != "websocket" or not key:
            return self._send(426, b"this is a WebSocket", "text/plain; charset=utf-8")
        q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        arg = lambda k, d="": (q.get(k) or [d])[0]
        self.protocol_version = "HTTP/1.1"          # browsers don't accept a 101 over HTTP/1.0
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", terminal.accept_key(key))
        self.send_header("Sec-WebSocket-Protocol", "lienzo")
        self.end_headers()
        self.close_connection = True
        ws = terminal.WS(self.rfile, self.wfile, self.connection)
        terminal.session(ws, arg("id"), arg("resume") == "1", arg("cols", "100"), arg("rows", "30"))
        STATE.invalidate()

    def do_POST(self):
        if not self._host_ok() or not self._origin_ok() or not secrets.compare_digest(self.headers.get("X-Lienzo") or "", TOKEN):
            return self._json(403, {"error": "petición no permitida"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(415, {"error": "solo JSON"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > BODY_MAX:
            return self._json(413, {"error": "demasiado grande"})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("se esperaba un objeto")
        except ValueError as exc:
            return self._json(400, {"error": "JSON ilegible: %s" % exc})
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/hive":
                res = hive_action(body)
            elif path == "/api/launch":
                res = launch.launch(_txt(body, "hive"), _txt(body, "name"), body.get("folder") or None,
                                    body.get("task") or "", body.get("model") or None, body.get("permissions") or None)
            elif path == "/api/close":
                res = launch.close(_txt(body, "id"), bool(body.get("delete")))
            elif path == "/api/notes":
                res = hives.write_notes(_txt(body, "id"), body.get("text"))
            elif path == "/api/folders":
                return self._json(200, folders.listing(body.get("path"), bool(body.get("hidden"))))
            elif path == "/api/folders/new":
                res = folders.new(body.get("parent"), body.get("name"))
            elif path == "/api/layout":
                res = store.save_layout(body.get("pos"), body.get("delete") or ())
            else:
                return self._json(404, {"error": "no encontrado"})
        except (ValueError, KeyError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        except Exception as exc:                      # noqa: BLE001
            return self._json(500, {"error": repr(exc)})
        STATE.invalidate()
        return self._json(200, res)


def serve(port=None):
    port = port or config.PORT
    upgrade()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    start_watcher()
    try:
        store.write(config.PID, "%d %d\n" % (os.getpid(), port))     # for `lienzo stop`
    except OSError:
        pass
    print("lienzo v2 at http://127.0.0.1:%d/" % port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(serve())
