"""The Claude Code sessions on this machine, read from what the CLI itself leaves behind.

  ~/.claude/sessions/<pid>.json   one per live process (terminal or background); it has its name,
                                  folder, status and `messagingSocketPath`: the address another
                                  session writes to with SendMessage.
  ~/.claude/jobs/<id>/state.json  one per background session of `claude agents`, even if its
                                  process has ended: it can be resumed with `claude attach <id>`.
"""
import glob
import json
import os
from datetime import datetime
from typing import Any

from . import config, store
from .store import read_json

Session = dict[str, Any]     # what is known about a session (see all())


def read_json_cached(path: str) -> Any:
    """read_json without reading again what hasn't changed (Claude's files are looked at often)."""
    return store.read_cached(path, read_json)


def alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False


def to_epoch(v: Any) -> float | None:
    """Claude Code's timestamps: milliseconds or ISO."""
    if isinstance(v, (int, float)):
        return v / 1000.0 if v > 1e11 else float(v)
    if isinstance(v, str) and v:
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def short(text: Any, n: int = 200) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def state(s: Session) -> str:
    """The same order as `claude agents`: a busy process wins, then how the job ended, then waiting."""
    proc, job, tempo = s.get("proc_status"), s.get("job_state"), s.get("tempo")
    if proc == "busy":
        return "working"
    if job in ("failed", "error"):
        return "failed"
    if job == "stopped" and proc != "busy":
        return "stopped"                        # closed with Ctrl+X or from the board: resumed with attach
    if job in ("done", "completed", "success"):
        return "done"
    # just opened with no message: Claude marks it “blocked”, but it is only waiting for you to write
    if proc == "idle" and "send a prompt to start" in (s.get("detail") or ""):
        return "idle"
    if proc == "waiting" or tempo == "blocked" or job in ("blocked", "needs_input"):
        return "needs-you"
    if not s.get("alive"):
        return "closed"
    if s.get("kind") == "job" and job == "working" and proc != "idle":
        return "working"
    return "idle"


def all() -> dict[str, Session]:
    """{session_id: session} for every Claude session that is open or listed in `claude agents`."""
    by_id: dict[str, Session] = {}
    for path in glob.glob(os.path.join(config.CLAUDE, "sessions", "*.json")):
        s = read_json_cached(path)
        # “spare” ones are pre-warmed by the daemon so the next one starts fast: they belong to nobody
        if not isinstance(s, dict) or s.get("spare") or not s.get("sessionId") or not alive(s.get("pid")):
            continue
        cwd = s.get("cwd") or ""
        by_id[s["sessionId"]] = {
            "id": s["sessionId"], "name": s.get("name") or os.path.basename(cwd) or s["sessionId"][:8],
            "kind": "job" if s.get("kind") == "bg" else "terminal",
            "cwd": cwd, "pid": s.get("pid"), "alive": True, "proc_status": s.get("status"),
            "job": s.get("jobId"), "socket": s.get("messagingSocketPath"),
            "since": to_epoch(s.get("startedAt")),
            "changed": to_epoch(s.get("statusUpdatedAt") or s.get("updatedAt")),
        }
    # A session can have several jobs: resuming it (claude --bg --resume) makes a new one and the old
    # one stays stopped in the list. The job of its live process wins; otherwise the latest touched.
    jobs: dict[str, tuple[tuple[bool, float], str, dict]] = {}
    for path in glob.glob(os.path.join(config.CLAUDE, "jobs", "*", "state.json")):
        j = read_json_cached(path)
        if not isinstance(j, dict):
            continue
        sid = j.get("sessionId") or j.get("resumeSessionId")
        if not sid:
            continue
        job = os.path.basename(os.path.dirname(path))
        rank = (job == (by_id.get(sid) or {}).get("job"), to_epoch(j.get("updatedAt")) or to_epoch(j.get("createdAt")) or 0)
        if sid not in jobs or rank > jobs[sid][0]:
            jobs[sid] = (rank, job, j)
    for sid, (_, job, j) in jobs.items():
        s = by_id.get(sid) or {"id": sid, "pid": None, "alive": False, "proc_status": None, "socket": None}
        s.update({
            "kind": "job", "in_agents": True, "job": job,
            "name": j.get("name") or s.get("name") or sid[:8],
            "cwd": j.get("cwd") or s.get("cwd") or "",
            "job_state": j.get("state"), "tempo": j.get("tempo"),
            "detail": short(j.get("detail") or (j.get("output") or {}).get("result"), 240),
            "since": to_epoch(j.get("createdAt")) or s.get("since"),
            "changed": max(filter(None, [to_epoch(j.get("updatedAt")), s.get("changed")]), default=None),
        })
        by_id[sid] = s
    for s in by_id.values():
        s["state"] = state(s)
        s["address"] = ("uds:" + s["socket"]) if s.get("alive") and s.get("socket") else None
    return by_id


def own() -> Session | None:
    """The Claude session running this code (e.g. `/hive` runs `lienzo join` through its Bash tool).

    Walks up the parent processes to the first one that has ~/.claude/sessions/<pid>.json: that file
    gives the current session, also after /clear. If none shows up, CLAUDE_CODE_SESSION_ID."""
    pid = os.getpid()
    for _ in range(40):
        s = read_json(os.path.join(config.CLAUDE, "sessions", "%d.json" % pid))
        if isinstance(s, dict) and s.get("sessionId"):
            return {"id": s["sessionId"], "cwd": s.get("cwd") or os.getcwd(), "name": s.get("name"),
                    "job": s.get("jobId"), "pid": pid}
        try:
            with open("/proc/%d/stat" % pid) as fh:
                pid = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        if pid <= 1:
            break
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return {"id": sid, "cwd": os.getcwd(), "name": None, "job": None, "pid": None} if sid else None


def transcript_folder(sid: str) -> str | None:
    """The folder of a closed session, from its transcript: `--resume` looks it up by project."""
    for path in glob.glob(os.path.join(config.CLAUDE, "projects", "*", sid + ".jsonl")):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for i, line in enumerate(fh):
                    if i > 200:
                        break
                    try:
                        cwd = json.loads(line).get("cwd")
                    except (ValueError, AttributeError):
                        continue
                    if cwd:
                        return cwd
        except OSError:
            continue
    return None
