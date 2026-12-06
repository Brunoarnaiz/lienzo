"""What the tests share: a fake ~/.claude, fake data and a fake `claude`, all in a temporary
folder. Import it before `lienzo` (it sets the environment).

It doesn't touch your sessions or launch any real one.
"""
import atexit
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout

TMP = tempfile.mkdtemp(prefix="lienzo-test-")
CLAUDE = os.path.join(TMP, "claude")
os.environ["CLAUDE_CONFIG_DIR"] = CLAUDE
os.environ["LIENZO_DATA"] = os.path.join(TMP, "data")
os.environ["LIENZO_CLAUDE_BIN"] = os.path.join(TMP, "bin", "claude")
DESKTOP = os.path.join(TMP, "home", "Desktop")
os.makedirs(DESKTOP, exist_ok=True)
os.environ["LIENZO_DESKTOP"] = DESKTOP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lienzo import config, hooks, store

PROJECT = os.path.join(TMP, "project")
os.makedirs(PROJECT, exist_ok=True)

_sleepers = {}


@atexit.register
def _clean_everything():
    for p in _sleepers.values():
        p.kill()
        p.wait()
    shutil.rmtree(TMP, ignore_errors=True)


def sid(n):
    return "%08x-0000-4000-8000-%012x" % (n, n)


def live_pid(n):
    """A pid that really exists for session n: 1 and 2 are this process and its parent; the
    others, a `sleep` that is killed when the tests end."""
    if n == 1:
        return os.getpid()
    if n == 2:
        return os.getppid()
    if n not in _sleepers:
        _sleepers[n] = subprocess.Popen(["sleep", "3600"])
    return _sleepers[n].pid


def live_session(n, name, bg=True, status="idle"):
    os.makedirs(os.path.join(CLAUDE, "sessions"), exist_ok=True)
    pid = live_pid(n)
    data = {"pid": pid, "sessionId": sid(n), "cwd": PROJECT, "kind": "bg" if bg else "interactive",
            "name": name, "status": status, "jobId": sid(n)[:8] if bg else None,
            "messagingSocketPath": "/run/test/%d.sock" % n, "startedAt": 1796339533884}
    with open(os.path.join(CLAUDE, "sessions", "%d.json" % pid), "w") as fh:
        json.dump(data, fh)
    if bg:
        closed_job(n, name, state="working")


def closed_job(n, name, state="done"):
    d = os.path.join(CLAUDE, "jobs", sid(n)[:8])
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w") as fh:
        json.dump({"sessionId": sid(n), "name": name, "cwd": PROJECT, "state": state}, fh)


def reset():
    store.forget()
    for d in (CLAUDE, config.DATA):
        shutil.rmtree(d, ignore_errors=True)
    for f in ("calls", "args", "rm-refuses"):
        try:
            os.remove(os.path.join(TMP, f))
        except FileNotFoundError:
            pass


def run_hook(event, data, *args):
    buf = io.StringIO()
    sys.stdin = io.StringIO(json.dumps(data))
    try:
        with redirect_stdout(buf):
            hooks.main([event, *args])
    finally:
        sys.stdin = sys.__stdin__
    return json.loads(buf.getvalue()) if buf.getvalue() else None


FAKE_CLAUDE = """#!/usr/bin/env bash
printf '%%s\\n' "$@" > "%(tmp)s/args"
echo "$*" >> "%(tmp)s/calls"
if [ "$1" = stop ]; then echo "stopped $2"; exit 0; fi
if [ "$1" = rm ]; then
  [ -e "%(tmp)s/rm-refuses" ] && { echo "has uncommitted changes in its worktree: not removed"; exit 1; }
  echo "removed $2"; exit 0
fi
[ "$1" = --bg ] || exit 3
grep -q '"hasTrustDialogAccepted": true' "$CLAUDE_CONFIG_DIR/.claude.json" 2>/dev/null \\
  || { echo "Workspace not trusted. Run claude"; exit 1; }
mkdir -p "$CLAUDE_CONFIG_DIR/jobs/abcd1234"
echo '{"sessionId": "%(sid)s", "name": "x", "state": "working"}' > "$CLAUDE_CONFIG_DIR/jobs/abcd1234/state.json"
echo "backgrounded · abcd1234 · x"
"""


def fake_claude(new_sid):
    os.makedirs(os.path.dirname(config.claude_bin()), exist_ok=True)
    with open(config.claude_bin(), "w") as fh:
        fh.write(FAKE_CLAUDE % {"tmp": TMP, "sid": new_sid})
    os.chmod(config.claude_bin(), 0o755)


def calls():
    try:
        with open(os.path.join(TMP, "calls")) as fh:
            return fh.read().splitlines()
    except FileNotFoundError:
        return []
