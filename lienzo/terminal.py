"""The terminal in a session's view: Claude Code inside the board, over a WebSocket.

This side decides what runs, never the page; the page only says which session it wants:
  - a session of `claude agents` (in the background, even if its process ended): `claude attach <job>`
  - a closed one that isn't in that list, and only if the page asks (the “resume it” button):
    `claude --bg --resume <id>` (with its hive's hooks) and then the attach.
Closing the tab or losing the connection only lets go of that attach: the session keeps running in
the background. A session open in a regular terminal can't be shared: its keyboard is that window.

The WebSocket is hand-made (RFC 6455, just enough): Lienzo has no dependencies.
  page → here   binary: what you type                 text: {"t": "size", "cols": C, "rows": R}
  here → page   binary: what the terminal draws        text: {"t": "info" | "error" | "end", ...}
"""
import base64
import fcntl
import hashlib
import json
import os
import re
import select
import signal
import socket
import struct
import subprocess
import termios
import threading
import time

from . import config, launch, sessions

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MSG = 1 << 20          # a huge paste, at most
MAX_TERMS = 12             # attaches open at once, across every tab
PING_EVERY = 25.0
SID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
JOB = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,63}$")   # never starts with “-”: it is not an option

_slots = threading.BoundedSemaphore(MAX_TERMS)


class Nope(Exception):
    """There is no terminal for that session; the text is for the person."""


class Closed(Nope):
    """It is closed and can be resumed: the page offers the button."""


def accept_key(key):
    return base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()


def plan(sid, resume=False):
    """{"argv", "cwd", "cmd"} to open the terminal of `sid`, or Nope saying why."""
    if not SID.match(sid or ""):
        raise Nope("I don't know that session")
    s = sessions.all().get(sid)
    if s and s.get("kind") == "job" and JOB.match(str(s.get("job") or "")):
        return {"argv": [config.claude_bin(), "attach", s["job"]], "cwd": s.get("cwd"), "cmd": "claude attach " + s["job"]}
    if s and s.get("alive"):
        raise Nope("it is open in a regular terminal and its keyboard is that window: write to it there. "
                   "If you close it, it can be resumed in the background from here.")
    if not resume:
        raise Closed("it is closed: resume it in the background to talk to it here")
    return {"resume": True}


def set_size(fd, cols, rows):
    try:
        cols, rows = max(20, min(int(cols), 500)), max(5, min(int(rows), 300))
    except (TypeError, ValueError):
        return
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def spawn(argv, cwd, cols, rows):
    """The attach in a new pty that is its controlling terminal (setsid -c): that way it gets
    SIGWINCH when the size changes and SIGHUP when it closes. No fork() in this threaded process."""
    master, slave = os.openpty()
    set_size(master, cols, rows)
    try:
        proc = subprocess.Popen(["setsid", "-c", *argv], stdin=slave, stdout=slave, stderr=slave,
                                cwd=launch.folder(cwd), env=launch.env(), close_fds=True)
    finally:
        os.close(slave)
    return proc, master


def finish(proc, master):
    try:
        os.close(master)              # hangs up the pty: the attach lets go by itself (the session goes on)
    except OSError:
        pass
    try:
        proc.wait(3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait(3)


class WS:
    """A server-side WebSocket over the connection http.server already opened."""

    def __init__(self, rfile, wfile, sock):
        self.r, self.w, self.sock = rfile, wfile, sock
        self.lock = threading.Lock()
        self.closed = False

    def send(self, op, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        n = len(data)
        head = bytes([0x80 | op]) + (bytes([n]) if n < 126 else
                                     bytes([126]) + struct.pack("!H", n) if n < 65536 else
                                     bytes([127]) + struct.pack("!Q", n))
        with self.lock:
            if self.closed:
                return False
            try:
                self.w.write(head + data)
                return True
            except OSError:
                self.closed = True
                return False

    def text(self, obj):
        return self.send(0x1, json.dumps(obj, ensure_ascii=False))

    def close(self, code=1000):
        self.send(0x8, struct.pack("!H", code))
        with self.lock:
            self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RD)       # wakes up whoever is waiting in recv()
        except OSError:
            pass

    def _read(self, n):
        data = self.r.read(n) if n else b""
        if data is None or len(data) < n:
            raise EOFError
        return data

    def recv(self):
        """(opcode, data) of a whole message, or None if it closed."""
        parts, op0 = [], None
        try:
            while True:
                h = self._read(2)
                fin, op, n = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x7F
                if not h[1] & 0x80:
                    return None                       # what a browser sends is masked
                if n == 126:
                    n = struct.unpack("!H", self._read(2))[0]
                elif n == 127:
                    n = struct.unpack("!Q", self._read(8))[0]
                if n > MAX_MSG:
                    return None
                key = self._read(4)
                data = self._read(n)
                if n:
                    k = (key * (n // 4 + 1))[:n]
                    data = (int.from_bytes(data, "big") ^ int.from_bytes(k, "big")).to_bytes(n, "big")
                if op == 0x8:
                    return None
                if op == 0x9:
                    self.send(0xA, data)
                    continue
                if op == 0xA:
                    continue
                if op:
                    op0 = op
                parts.append(data)
                if sum(map(len, parts)) > MAX_MSG:
                    return None
                if fin:
                    return op0, b"".join(parts)
        except (EOFError, OSError, struct.error):
            return None


def session(ws, sid, resume=False, cols=100, rows=30):
    """The whole life of a /api/term WebSocket: from the requested session until it closes."""
    if not _slots.acquire(blocking=False):
        ws.text({"t": "error", "msg": "there are already %d terminals open on the board: close one" % MAX_TERMS})
        return ws.close()
    try:
        try:
            p = plan(sid, resume)
            if p.get("resume"):
                ws.text({"t": "info", "msg": "resuming it in the background: claude --bg --resume " + sid})
                try:
                    job, cwd = launch.resume(sid)
                except ValueError as exc:
                    raise Nope(str(exc)) from exc
                p = {"argv": [config.claude_bin(), "attach", job], "cwd": cwd, "cmd": "claude attach " + job}
            proc, master = spawn(p["argv"], p["cwd"], cols, rows)
        except (Nope, OSError) as exc:
            ws.text({"t": "error", "msg": str(exc), "resumable": isinstance(exc, Closed)})
            return ws.close()
        ws.text({"t": "info", "msg": "$ " + p["cmd"], "cmd": p["cmd"]})
        stop = threading.Event()

        def pump():                                   # from the pty to the page
            quiet = time.time()
            while not stop.is_set():
                try:
                    ready, _, _ = select.select([master], [], [], 0.5)
                    data = os.read(master, 65536) if ready else None
                except OSError:
                    break                             # EIO: the attach ended
                if data == b"":
                    break
                if data:
                    quiet = time.time()
                    if not ws.send(0x2, data):
                        break
                elif time.time() - quiet > PING_EVERY:
                    quiet = time.time()
                    ws.send(0x9, b"")
            if not stop.is_set():
                try:
                    code = proc.wait(5)
                except subprocess.TimeoutExpired:
                    code = None
                ws.text({"t": "end", "code": code})
                ws.close()

        thread = threading.Thread(target=pump, daemon=True)
        thread.start()
        try:
            while True:
                m = ws.recv()
                if m is None:
                    break
                op, data = m
                if op == 0x2:
                    os.write(master, data)
                elif op == 0x1:
                    try:
                        msg = json.loads(data)
                    except ValueError:
                        continue
                    if isinstance(msg, dict) and msg.get("t") == "size":
                        set_size(master, msg.get("cols"), msg.get("rows"))
        except OSError:
            pass
        finally:
            stop.set()
            thread.join(2)
            finish(proc, master)
            ws.close()
    finally:
        _slots.release()
