"""Opening background Claude sessions (`claude --bg`) inside a hive.

This side decides what runs: the page or the CLI only give hive, name, folder, task, model and
permission mode, and everything goes as arguments of a list (never through a shell).
"""
import os
import re
import shlex
import subprocess
import time

from . import config, folders, hives, sessions, trust

PERMISSIONS = ("", "acceptEdits", "auto", "plan", "manual", "dontAsk", "bypassPermissions")
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]{0,63}$")
# What the Claude session Lienzo was started from leaves in the environment: the new session is
# not that one, and with these set it would think it is running inside it.
INHERITED = re.compile(r"^(CLAUDECODE|CLAUDE_CODE_.*|CLAUDE_PID|CLAUDE_JOB_DIR|CLAUDE_EFFORT)$")


def env() -> dict[str, str]:
    out = {k: v for k, v in os.environ.items() if not INHERITED.match(k)}
    out.update(TERM="xterm-256color", COLORTERM="truecolor")
    if "UTF-8" not in (out.get("LANG") or "").upper():
        out["LANG"] = "C.UTF-8"
    return out


def folder(cwd: str | None) -> str:
    return cwd if cwd and os.path.isdir(cwd) else config.HOME


def job_of(output: str | None, sid: str | None = None) -> str | None:
    """The id `claude --bg` prints (“backgrounded · <id> · name”), the one `claude attach` takes."""
    m = re.search(r"backgrounded\s*·\s*([0-9a-f]{6,})", output or "")
    if m:
        return m.group(1)
    ids = re.findall(r"\b[0-9a-f]{8}\b", output or "")
    if sid and (not ids or sid[:8] in ids):
        return sid[:8]
    return ids[-1] if ids else None


def _run(args, cwd):
    try:
        r = subprocess.run([config.claude_bin(), "--bg", *args], cwd=cwd, env=env(),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("couldn't run claude: %s" % exc) from exc
    return r, ((r.stdout or "") + (r.stderr or "")).strip()


def bg(args: list[str], cwd: str | None) -> tuple[str, str]:
    """claude --bg …: (job, output). On failure, ValueError saying why.

    Launching from the board in a folder means trusting it: it is recorded as trusted first
    (trust.py), since a background session can't ask. If it still says no (another Claude session
    rewrote ~/.claude.json at that moment), it is recorded again and retried."""
    cwd = folder(cwd)
    trust.trust(cwd)
    r, output = _run(args, cwd)
    if r.returncode and "not trusted" in output:
        trust.trust(cwd)
        time.sleep(0.5)
        r, output = _run(args, cwd)
    job = job_of(output)
    if r.returncode and "not trusted" in output:
        raise ValueError(
            "Claude still doesn't trust the folder “%s” even though I recorded it as trusted. "
            "Open it once by hand in that folder (in a terminal: cd %s && claude), answer that you trust it, "
            "close it and launch the session from here again."
            % (folders.pretty(folder(cwd)), shlex.quote(folder(cwd))))
    if r.returncode or not job:
        last = output.splitlines()[-1][:400] if output else "it said nothing"
        raise ValueError("claude --bg exited with code %d: %s" % (r.returncode, last))
    return job, output


def sid_of_job(job: str, wait: float = 6.0) -> str | None:
    """The session_id of a job just launched: its state.json takes a moment to show up."""
    end = time.time() + wait
    while True:
        st = sessions.read_json(os.path.join(config.CLAUDE, "jobs", job, "state.json")) or {}
        sid = st.get("sessionId") or st.get("resumeSessionId")
        if sid or time.time() >= end:
            return sid
        time.sleep(0.3)


def flags(slug: str, name: str | None = None, model: str | None = None, permissions: str | None = None) -> list[str]:
    # No --add-dir for the notes: a background session refuses to start with an added folder you
    # don't trust. The permission rule in settings.json is enough (hives.write_settings).
    out = ["--settings", hives.write_settings(slug)]
    if name:
        out += ["-n", name]
    if model:
        if not MODEL.match(model):
            raise ValueError("that doesn't look like a model: %r" % model)
        out += ["--model", model]
    if permissions:
        if permissions not in PERMISSIONS:
            raise ValueError("unknown permission mode: %r" % permissions)
        out += ["--permission-mode", permissions]
    return out


def launch(slug: str, name: str, cwd: str | None = None, task: str = "", model: str | None = None,
           permissions: str | None = None) -> dict:
    """Opens a new background session in the hive. Returns {"job", "id", "name"}."""
    c = hives.load(slug)
    if not c:
        raise ValueError("there is no hive “%s”" % slug)
    name = " ".join(str(name or "").split())[:60]
    if not name:
        raise ValueError("give the session a name")
    # with two sessions of the same name, a message by name wouldn't know which one it is for
    ses = sessions.all()
    if any(((ses.get(o) or {}).get("name") or r.get("name") or "").lower() == name.lower()
           for o, r in c["sessions"].items()):
        raise ValueError("there is already a session “%s” in the hive: give it another name" % name)
    cwd = os.path.abspath(os.path.expanduser(cwd)) if cwd else c["folder"]
    if not os.path.isdir(cwd):
        raise ValueError("the folder %s does not exist" % cwd)
    task = str(task or "").strip()
    # No task, no message: the session opens idle (“idle — send a prompt to start”) and spends
    # nothing until you write to it from its session view. Its role in the hive reaches it anyway,
    # through the SessionStart hook.
    args = flags(slug, name, model, permissions)
    if task:
        args.append("I've just opened you in the hive “%s” of Lienzo v2. Your task:\n\n%s" % (c["name"], task))
    job, _ = bg(args, cwd)
    sid = sid_of_job(job)
    if sid:                         # the SessionStart hook adds it too; this way it shows up on the board right away
        hives.add(slug, sid, name=name, cwd=cwd, origin="launched")
    return {"ok": True, "job": job, "id": sid, "name": name}


def resume(sid: str) -> tuple[str, str]:
    """Reopens a closed session in the background (`claude --bg --resume`), with its hive's hooks if
    it is in one. Returns the job and the folder."""
    s = sessions.all().get(sid) or {}
    c = hives.of_session(sid)
    cwd = s.get("cwd") or ((c or {}).get("sessions", {}).get(sid) or {}).get("cwd") or sessions.transcript_folder(sid)
    if not cwd:
        raise ValueError("I can't find its conversation in %s/projects" % config.tilde(config.CLAUDE))
    extra = flags(c["slug"]) if c else []
    job, output = bg(["--resume", sid, *extra], cwd)
    return job_of(output, sid) or job, cwd


JOB = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,63}$")   # never starts with “-”: it is not an option


def _last(output, n=300):
    return output.splitlines()[-1][:n] if output else "nothing else"


def _claude(*args: str) -> tuple[int, str]:
    try:
        r = subprocess.run([config.claude_bin(), *args], env=env(), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("couldn't run claude %s: %s" % (args[0], exc)) from exc
    output = ((r.stdout or "") + (r.stderr or "")).strip()
    return r.returncode, output


def close(sid: str, delete: bool = False) -> dict:
    """Closes a background session, like Ctrl+X in `claude agents`.

    delete=False  `claude stop <job>`: stops the process, keeps the conversation and the session
                  stays in the list as stopped (it is resumed from its session view). Its card
                  stays in the hive.
    delete=True   also `claude rm <job>`: removes it from the list, and its card leaves the hive
                  (the notes are kept in notes/loose). It is the careful `rm`: if its worktree has
                  uncommitted changes, Claude refuses and says why (Ctrl+X would delete them).

    A session open in a regular terminal is not closed from here: it is somebody's window."""
    s = sessions.all().get(sid)
    if not s:
        raise ValueError("I don't know that session")
    job = str(s.get("job") or "")
    if s.get("kind") != "job" or not JOB.match(job):
        raise ValueError("it is open in a regular terminal: close it in its window (/exit or Ctrl+D)")
    if s.get("alive"):
        code, output = _claude("stop", job)
        if code:
            raise ValueError("claude stop exited with code %d: %s" % (code, _last(output)))
    if not delete:
        return {"ok": True, "job": job, "done": "stopped"}
    code, output = _claude("rm", job)
    if code:
        raise ValueError("Claude won't remove it from the list: %s" % _last(output, 400))
    if hives.of_session(sid):
        hives.remove(sid)
    return {"ok": True, "job": job, "done": "deleted"}
