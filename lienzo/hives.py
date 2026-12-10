"""Hives: flat groups of Claude sessions. No queens, no workers, no levels.

On disk (config.DATA/hives/<slug>/):
  hive.json        {"format", "name", "folder", "created", "sessions": {<session_id>: {...}},
                    "wires": [[sid_a, sid_b], ...]}
  notes/*.md       each session's notes: what the board shows of it; the session keeps them
  messages.jsonl   what they have said to each other through SendMessage (the PostToolUse hook logs it)
  settings.json    the hooks Lienzo launches or resumes this hive's sessions with

A session is in one hive at most: adding it to another one moves it (with its notes).

Wires: they join two sessions of the same hive and say who talks to whom. A hive with no wires is
open (everybody talks to everybody); as soon as it has one, each session only talks to the ones
it is wired to: that is what it is told and what the PreToolUse hook of SendMessage lets through.
"""
import json
import os
import re
import shutil
import time
import unicodedata
from typing import Any

from . import config, folders, sessions, store
from .store import Json, lock

Hive = Json      # what is in hive.json, plus its “slug”

MAX_NOTES = 200 * 1024       # notes are a summary, not a diary
MAX_MESSAGE = 600            # what is kept of each message (the whole text is in the transcript)


# ---------------------------------------------------------------- disk

def now() -> float:
    return round(time.time(), 1)


def slugify(name: Any) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:40].strip("-")


def hive_dir(slug: str) -> str:
    return os.path.join(config.HIVES, slug)


_write = store.write
_write_json = store.write_json


def load(slug: str | None) -> Hive | None:
    """A hive from disk, already in the current format (store.migrate_hive)."""
    if not slug or "/" in slug or slug.startswith("."):
        return None
    store.migrate_data()
    c = store.read_json(os.path.join(hive_dir(slug), "hive.json"))
    if not isinstance(c, dict):
        return None
    c = store.migrate_hive(c)
    c["slug"] = slug
    return c


def save(c: Hive) -> None:
    store.check_format(c)
    c["format"] = store.HIVE_FORMAT
    _write_json(os.path.join(hive_dir(c["slug"]), "hive.json"), c)


def list_hives() -> list[Hive]:
    store.migrate_data()
    try:
        slugs = sorted(os.listdir(config.HIVES))
    except OSError:
        return []
    return [c for c in (load(s) for s in slugs) if c]


def resolve(text: str | None) -> Hive | None:
    """A hive by its slug or its name."""
    text = (text or "").strip()
    c = load(slugify(text))
    if c:
        return c
    return next((c for c in list_hives() if c["name"].lower() == text.lower()), None)


def of_session(sid: str | None) -> Hive | None:
    """The hive of a session, or None."""
    return next((c for c in list_hives() if sid in c["sessions"]), None)


# ---------------------------------------------------------------- hives

def create(name: str, folder: str | None = None) -> Hive:
    name = " ".join(str(name or "").split())[:60]
    slug = slugify(name)
    if not slug:
        raise ValueError("la colmena necesita un nombre con al menos una letra o un número")
    folder = os.path.abspath(os.path.expanduser(folder)) if folder else config.DESKTOP
    if not os.path.isdir(folder):
        raise ValueError("la carpeta %s no existe" % folder)
    with lock():
        if load(slug):
            raise ValueError("ya hay una colmena «%s»" % slug)
        c: Hive = {"format": store.HIVE_FORMAT, "name": name, "slug": slug, "folder": folder,
                   "created": now(), "sessions": {}, "wires": []}
        save(c)
        write_settings(slug)
    return c


def delete(slug: str) -> Json:
    """Nothing is really deleted: the folder goes to the trash, with its notes and messages."""
    with lock():
        c = load(slug)
        if not c:
            raise ValueError("no hay ninguna colmena «%s»" % slug)
        os.makedirs(config.TRASH, exist_ok=True)
        target = os.path.join(config.TRASH, "%s-%s" % (slug, time.strftime("%Y%m%d-%H%M%S")))
        shutil.move(hive_dir(slug), target)
    return {"ok": True, "trash": target}


def rename(slug: str, name: str) -> Hive:
    name = " ".join(str(name or "").split())[:60]
    if not name:
        raise ValueError("falta el nombre")
    with lock():
        c = load(slug)
        if not c:
            raise ValueError("no hay ninguna colmena «%s»" % slug)
        c["name"] = name
        save(c)
    return c


# ---------------------------------------------------------------- notes

def template(filename: str, **vals: Any) -> str:
    with open(os.path.join(config.TEMPLATES, filename), encoding="utf-8") as fh:
        text = fh.read()
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(vals.get(m.group(1), "")), text)


def notes_path(c: Hive, sid: str) -> str | None:
    rel = (c["sessions"].get(sid) or {}).get("notes")
    return os.path.join(hive_dir(c["slug"]), rel) if rel else None


def _notes(c: Hive, sid: str) -> str:
    """The path of the notes of a session that is in hive c."""
    path = notes_path(c, sid)
    if not path:
        raise ValueError("esa sesión no está en la colmena «%s»" % c.get("name"))
    return path


def _read_text(path: str | None) -> str:
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(MAX_NOTES)
    except OSError:
        return ""


def read_notes(c: Hive, sid: str) -> str:
    return store.read_cached(notes_path(c, sid), _read_text)


def write_notes(sid: str, text: Any) -> Json:
    text = str(text or "")
    if len(text.encode("utf-8")) > MAX_NOTES:
        raise ValueError("las notas pasan de %d KB" % (MAX_NOTES // 1024))
    with lock():
        c = of_session(sid)
        if not c:
            raise ValueError("esa sesión no está en ninguna colmena")
        _write(_notes(c, sid), text)
    return {"ok": True}


# ---------------------------------------------------------------- sessions in hives

def add(slug: str, sid: str, name: str | None = None, cwd: str | None = None, origin: str = "lienzo") -> Hive:
    """Puts a session in a hive (if it was in another one, it moves with its notes). Idempotent."""
    if not re.match(r"^[0-9a-f-]{8,64}$", sid or ""):
        raise ValueError("no conozco esa sesión")
    s = sessions.all().get(sid) or {}
    name = name or s.get("name") or sid[:8]
    cwd = cwd or s.get("cwd") or sessions.transcript_folder(sid) or ""
    with lock():
        c = load(slug)
        if not c:
            raise ValueError("no hay ninguna colmena «%s»" % slug)
        if sid in c["sessions"]:
            return c
        old = of_session(sid)
        text = None
        if old:                                     # it moves: its notes go with it
            old_notes = notes_path(old, sid)
            text = _read_text(old_notes)
            try:
                if old_notes:
                    os.remove(old_notes)
            except OSError:
                pass
            del old["sessions"][sid]
            _drop_wires(old, sid)
            save(old)
        rel = os.path.join("notes", "%s-%s.md" % (slugify(name) or "session", sid[:8]))
        c["sessions"][sid] = {"name": name, "cwd": cwd, "since": now(), "origin": origin, "notes": rel}
        save(c)
        path = _notes(c, sid)
        if text is None and os.path.exists(path):
            return c
        loose = os.path.join(hive_dir(slug), "notes", "loose", os.path.basename(path))
        if text is None and os.path.exists(loose):       # back to a hive it had left
            os.replace(loose, path)
            return c
        _write(path, text if text is not None else template(
            "notes.md", name=name, hive=c["name"], folder=folders.pretty(cwd) if cwd else "—",
            date=time.strftime("%Y-%m-%d")))
    return c


def remove(sid: str) -> Json:
    """Takes it out of its hive. Its notes stay in the hive's folder, in notes/loose/."""
    with lock():
        c = of_session(sid)
        if not c:
            raise ValueError("esa sesión no está en ninguna colmena")
        path = notes_path(c, sid)
        if path and os.path.exists(path):
            target = os.path.join(hive_dir(c["slug"]), "notes", "loose", os.path.basename(path))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(path, target)
        del c["sessions"][sid]
        _drop_wires(c, sid)
        save(c)
    return {"ok": True}


# ---------------------------------------------------------------- wires

def _pair(a, b):
    return sorted([a, b])


def wires(c: Hive) -> list[list[str]]:
    """A hive's wires, only between sessions still in it, without repeats."""
    seen, out = set(), []
    for pair in c.get("wires") or []:
        if not (isinstance(pair, list) and len(pair) == 2):
            continue
        a, b = _pair(*pair)
        if a != b and a in c["sessions"] and b in c["sessions"] and (a, b) not in seen:
            seen.add((a, b))
            out.append([a, b])
    return out


def _drop_wires(c, sid):
    c["wires"] = [p for p in wires(c) if sid not in p]


def connect(slug: str, a: str, b: str) -> Json:
    """Lays a wire between two sessions of the same hive. Idempotent."""
    with lock():
        c = load(slug)
        if not c:
            raise ValueError("no hay ninguna colmena «%s»" % slug)
        if a == b:
            raise ValueError("una conexión une dos sesiones distintas")
        if a not in c["sessions"] or b not in c["sessions"]:
            raise ValueError("solo se pueden conectar sesiones de la misma colmena")
        current = wires(c)
        if _pair(a, b) not in current:
            current.append(_pair(a, b))
        c["wires"] = current
        save(c)
    return {"ok": True, "wires": c["wires"]}


def disconnect(slug: str, a: str, b: str) -> Json:
    with lock():
        c = load(slug)
        if not c:
            raise ValueError("no hay ninguna colmena «%s»" % slug)
        c["wires"] = [p for p in wires(c) if p != _pair(a, b)]
        save(c)
    return {"ok": True, "wires": c["wires"]}


def can_talk(c: Hive, a: str, b: str) -> bool:
    """Whether `a` may write to `b`, both being in hive c (no wires: yes)."""
    ws = wires(c)
    return not ws or _pair(a, b) in ws


# ---------------------------------------------------------------- messages

def record_message(from_sid: str, to: Any, text: Any) -> Json | None:
    """Logged by the PostToolUse hook of SendMessage. `to`: the address or the name it used."""
    c = of_session(from_sid)
    if not c:
        return None
    ses = sessions.all()
    to_sid = recipient(to, ses, c)
    line = {"t": now(), "from": from_sid, "to": to_sid, "recipient": str(to or "")[:200],
            "text": sessions.short(text, MAX_MESSAGE)}
    with lock():
        path = os.path.join(hive_dir(c["slug"]), "messages.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    return line


def recipients(to: Any, ses: dict[str, Json], c: Hive | None = None) -> list[str]:
    """The sessions a SendMessage may go to. By address (uds:…) it is one at most; by name there may
    be several: every live one with that name and, if its hive is given, the hive's sessions with
    that name (even closed ones). The hive's come first."""
    to = str(to or "").strip()
    if to.startswith("uds:"):
        return [s["id"] for s in ses.values() if s.get("socket") == to[4:]][:1]
    name = to.split(" [", 1)[0].strip().lower()
    if not name:
        return []
    out = []
    for sid, reg in ((c or {}).get("sessions") or {}).items():
        if name in ((ses.get(sid) or {}).get("name", "").lower(), str(reg.get("name") or "").lower()):
            out.append(sid)
    out += [s["id"] for s in ses.values() if (s.get("name") or "").lower() == name and s["id"] not in out]
    return out


def recipient(to: Any, ses: dict[str, Json], c: Hive | None = None) -> str | None:
    """The session a SendMessage goes to, if it is known which one (None if not, or if in doubt)."""
    rs = recipients(to, ses, c)
    if len(rs) == 1:
        return rs[0]
    in_hive = [r for r in rs if r in ((c or {}).get("sessions") or {})]
    return in_hive[0] if len(in_hive) == 1 else None


def messages(slug: str, n: int = 80) -> list[Json]:
    return store.read_cached(os.path.join(hive_dir(slug), "messages.jsonl"), _read_messages)[-n:]


def _read_messages(path, n=200):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 256 * 1024))
            lines = fh.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(store.migrate_message(json.loads(line)))
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------- what each session knows

def teammates(c: Hive, sid: str, ses: dict[str, Json] | None = None) -> list[Json]:
    """Who `sid` can talk to: the whole hive, or only its wires if the hive has any."""
    ses = sessions.all() if ses is None else ses
    out = []
    for oid, reg in c["sessions"].items():
        if oid == sid or not can_talk(c, sid, oid):
            continue
        s = ses.get(oid) or {}
        out.append({"id": oid, "name": s.get("name") or reg.get("name") or oid[:8],
                    "state": s.get("state") or "closed", "address": s.get("address"),
                    "notes": notes_path(c, oid)})
    return sorted(out, key=lambda p: p["name"].lower())


def signature(c: Hive, sid: str, ses: dict[str, Json] | None = None) -> str:
    """What changes when a session has to be told its teammates again."""
    return ("wires|" if wires(c) else "") + "|".join(
        "%s=%s" % (p["id"][:8], p["address"] or "-") for p in teammates(c, sid, ses))


def teammate_list(c: Hive, sid: str, ses: dict[str, Json] | None = None) -> str:
    ps = teammates(c, sid, ses)
    wired = bool(wires(c))
    if not ps:
        if wired and len(c["sessions"]) > 1:
            return ("_This hive talks through wires and you have none: right now you can't write to "
                    "anybody in the hive. If you need someone, ask the person to lay a wire on the board._")
        return "_There is nobody else in the hive yet._"
    rows = []
    if wired:
        rows.append("This hive talks through wires: you can only write to these sessions (the board will "
                    "block the others). If you need another one, ask the person to lay a wire.\n")
    for p in ps:
        how = ("SendMessage to `%s`" % p["address"]) if p["address"] else "closed now (gets no messages)"
        rows.append("- “%s” · %s · %s · notes: `%s`" % (p["name"], p["state"], how, p["notes"]))
    return "\n".join(rows)


def brief(c: Hive, sid: str, ses: dict[str, Json] | None = None) -> str:
    """A session's role in its hive: it gets it on joining, on starting and after compacting."""
    return template("brief.md", hive=c["name"], notes=notes_path(c, sid),
                    teammates=teammate_list(c, sid, ses), lienzo=config.LIENZO_BIN)


def remember_signature(slug: str, sid: str, value: str) -> None:
    with lock():
        c = load(slug)
        if c and sid in c["sessions"]:
            c["sessions"][sid]["signature"] = value
            save(c)


# ---------------------------------------------------------------- hooks of the sessions launched from here

def settings_path(slug: str) -> str:
    return os.path.join(hive_dir(slug), "settings.json")


def write_settings(slug: str) -> str:
    """The hooks Lienzo launches or resumes this hive's sessions with (--settings).

    The hive goes in the SessionStart command: a background session is started by the daemon and
    doesn't inherit our environment, so it puts itself in its hive when it is born."""
    env = "LIENZO_DATA=%s " % _q(config.DATA) if (os.environ.get("LIENZO_DATA") or os.environ.get("LIENZO_DATOS")) else ""
    cmd = lambda *a: env + "bash " + " ".join(_q(x) for x in (config.HOOK, *a))
    # The notes are outside each session's working folder: without this, a background session would
    # sit waiting for permission every time it updates its own. “//” is an absolute path.
    notes = "//" + os.path.join(hive_dir(slug), "notes").lstrip("/") + "/**"
    data = {"permissions": {"allow": ["Read(%s)" % notes, "Edit(%s)" % notes, "Write(%s)" % notes]},
            "hooks": {
        "SessionStart": [{"hooks": [{"type": "command", "command": cmd("SessionStart", slug), "timeout": 20}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": cmd("UserPromptSubmit"), "timeout": 15}]}],
        "PreToolUse": [{"matcher": "SendMessage",
                        "hooks": [{"type": "command", "command": cmd("PreToolUse"), "timeout": 15}]}],
        "PostToolUse": [{"matcher": "SendMessage",
                         "hooks": [{"type": "command", "command": cmd("PostToolUse"), "timeout": 15}]}],
    }}
    _write_json(settings_path(slug), data)
    return settings_path(slug)


def _q(s):
    s = str(s)
    return s if re.match(r"^[A-Za-z0-9_./:=@%+-]+$", s) else "'" + s.replace("'", "'\\''") + "'"


# ---------------------------------------------------------------- what the board draws

def _pretty(path):
    return folders.pretty(path) if path else ""


def board_state() -> Json:
    ses = sessions.all()
    members = set()
    out = []
    for c in list_hives():
        cards = []
        for sid, reg in c["sessions"].items():
            members.add(sid)
            s = ses.get(sid) or {}
            path = notes_path(c, sid)
            try:
                mtime = os.path.getmtime(path) if path else None
            except OSError:
                mtime = None
            cards.append({
                "id": sid, "name": s.get("name") or reg.get("name") or sid[:8],
                "state": s.get("state") or "closed", "alive": bool(s.get("alive")),
                "kind": s.get("kind") or "closed", "job": s.get("job"),
                "in_agents": bool(s.get("in_agents")), "address": s.get("address"),
                "cwd": _pretty(s.get("cwd") or reg.get("cwd")), "detail": s.get("detail") or "",
                "changed": s.get("changed"), "since": reg.get("since"),
                "notes": read_notes(c, sid), "notes_path": config.tilde(path), "notes_mtime": mtime,
            })
        order = {"needs-you": 0, "working": 1, "idle": 2, "done": 3, "stopped": 3, "failed": 3, "closed": 4}
        cards.sort(key=lambda t: (order.get(t["state"], 5), -(t["since"] or 0)))
        out.append({"slug": c["slug"], "name": c["name"], "folder": _pretty(c["folder"]),
                    "folder_abs": c["folder"], "created": c.get("created"), "sessions": cards,
                    "wires": wires(c),
                    "messages": messages(c["slug"], 60)})
    loose = [{"id": s["id"], "name": s["name"], "state": s["state"], "kind": s["kind"],
              "cwd": _pretty(s.get("cwd")), "changed": s.get("changed"), "alive": bool(s.get("alive")),
              "in_agents": bool(s.get("in_agents")), "job": s.get("job"), "address": s.get("address"),
              "detail": s.get("detail") or ""}
             for s in ses.values() if s["id"] not in members and (s.get("alive") or s.get("in_agents"))]
    loose.sort(key=lambda s: -(s["changed"] or 0))
    return {"hives": out, "loose": loose}
