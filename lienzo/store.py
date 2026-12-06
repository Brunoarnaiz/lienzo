"""Lienzo's files: writing them without leaving them half-done, the lock, and their format.

Every file Lienzo keeps carries its format number ("format"). An old one is brought up to date
(migrate_*) and written in the current format the next time it is saved. A file with a newer
format was written by a newer Lienzo: whatever is understood is read, but it is never overwritten
(what this version doesn't know would be lost).

  hive.json     format 2 (0.6.0, English keys). Format 1 (0.5.0) was colmena.json with Spanish keys
                (“formato”, “nombre”, “sesiones”, “cables”…); before that, the same without a number.
  layout.json   format 2: {"format": 2, "pos": {<slug>|s:<session>: {x, y}}}. Format 1 said “formato”;
                before that, the bare dict of positions.

The data folder itself moved in format 2 (migrate_data): colmenas/ → hives/, fichas/ → notes/,
mensajes.jsonl → messages.jsonl, papelera/ → trash/. Symlinks are left at the old names: sessions
that are already running were launched with --settings …/colmenas/<slug>/settings.json and were told
where their notes were.
"""
import contextlib
import fcntl
import json
import os
import threading
from collections.abc import Callable, Iterable, Iterator
from typing import Any, TypeVar

from . import config

Json = dict[str, Any]
T = TypeVar("T")

HIVE_FORMAT = 2
LAYOUT_FORMAT = 2


class NewerFormat(ValueError):
    """The file was written by a newer Lienzo than this one."""


# ---------------------------------------------------------------- reading and writing

def read_json(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


_cache: dict[tuple[str, Any], tuple[tuple[int, int, int], Any]] = {}   # (path, reader) → ((mtime_ns, size, inode), data)
_cache_lock = threading.Lock()


def read_cached(path: str | None, reader: Callable[[Any], T]) -> T:
    """reader(path), but without reading again what hasn't changed since last time. For what is
    looked at every time the board is drawn (Claude's files, the notes, the messages). The result
    is shared: don't modify it."""
    if not path:
        return reader(path)
    try:
        st = os.stat(path)
    except OSError:
        return reader(path)
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    k = (path, getattr(reader, "__qualname__", id(reader)))
    with _cache_lock:
        hit = _cache.get(k)
    if hit and hit[0] == key:
        return hit[1]
    data = reader(path)
    with _cache_lock:
        if len(_cache) > 4000:
            _cache.clear()
        _cache[k] = (key, data)
    return data


def forget() -> None:
    """Empties read_cached's cache and checks the data folder again (the tests rewrite files in the
    same instant and build old data folders)."""
    global _migrated
    with _cache_lock:
        _cache.clear()
    _migrated = False


def write(path: str, text: str, mode: int | None = None) -> None:
    """Writes to a temporary file and moves it into place in one go: a file is never left half-done."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def write_json(path: str, data: Any) -> None:
    write(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


_held = threading.local()


@contextlib.contextmanager
def lock() -> Iterator[None]:
    """One lock for all the data: the server, the hooks and the CLI write at the same time.
    Reentrant within a thread (loading a hive may migrate the data folder while the lock is held)."""
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    os.makedirs(config.DATA, exist_ok=True)
    with open(os.path.join(config.DATA, ".lock"), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0
            fcntl.flock(fh, fcntl.LOCK_UN)


# ---------------------------------------------------------------- hive.json

_HIVE_KEYS = {"formato": "format", "nombre": "name", "carpeta": "folder", "creada": "created",
              "sesiones": "sessions", "cables": "wires"}
_SESSION_KEYS = {"nombre": "name", "desde": "since", "origen": "origin", "ficha": "notes", "firma": "signature"}
_ORIGINS = {"lanzada": "launched", "/colmena": "/hive"}


def _version(d: Json, key: str) -> int:
    n = d.get(key) or 0
    return n if isinstance(n, int) and n >= 0 else 0


def migrate_hive(c: Json) -> Json:
    """A hive read from disk, brought up to date. Writes nothing."""
    n = _version(c, "format")
    if "format" not in c:                                   # format 0 or 1: Spanish keys
        n = _version(c, "formato")
        c = {_HIVE_KEYS.get(k, k): v for k, v in c.items()}
        sessions = c.get("sessions")
        if isinstance(sessions, dict):
            for sid, old in list(sessions.items()):
                if not isinstance(old, dict):
                    continue
                reg = {_SESSION_KEYS.get(k, k): v for k, v in old.items() if k != "enganche"}
                if isinstance(reg.get("notes"), str) and reg["notes"].startswith("fichas/"):
                    reg["notes"] = "notes/" + reg["notes"][len("fichas/"):]
                origin = reg.get("origin")
                if isinstance(origin, str):
                    reg["origin"] = _ORIGINS.get(origin, origin)
                sessions[sid] = reg
    if n < 1:
        ses = c.get("sessions")
        c["sessions"] = {k: v for k, v in ses.items() if isinstance(v, dict)} if isinstance(ses, dict) else {}
        ws = c.get("wires")
        c["wires"] = [p for p in ws if isinstance(p, list) and len(p) == 2] if isinstance(ws, list) else []
    c["format"] = max(n, HIVE_FORMAT)
    return c


def check_format(c: Json, what: str = "hive.json") -> None:
    if _version(c, "format") > HIVE_FORMAT:
        raise NewerFormat("%s was written by a newer Lienzo (format %s; this one understands up to %d): "
                          "update Lienzo before changing it" % (what, c.get("format"), HIVE_FORMAT))


# ---------------------------------------------------------------- the data folder (format 1 → 2)

_migrated = False
_MESSAGE_KEYS = {"de": "from", "a": "to", "para": "recipient", "texto": "text"}


def migrate_message(m: Any) -> Any:
    """A line of messages.jsonl in the current keys (old lines said “de”, “a”, “para”, “texto”)."""
    if isinstance(m, dict) and "texto" in m:
        return {_MESSAGE_KEYS.get(k, k): v for k, v in m.items()}
    return m


def _move_and_link(old: str, new: str) -> None:
    """Renames old → new and leaves a symlink at the old name (relative, so the folder can move)."""
    if os.path.isdir(old) and not os.path.islink(old) and not os.path.lexists(new):
        os.rename(old, new)
    if os.path.isdir(new) and not os.path.lexists(old):
        os.symlink(os.path.basename(new), old)


def _migrate_hive_dir(d: str) -> None:
    old_json, new_json = os.path.join(d, "colmena.json"), os.path.join(d, "hive.json")
    if os.path.isfile(old_json) and not os.path.lexists(new_json):
        c = read_json(old_json)
        if isinstance(c, dict):
            c = migrate_hive(c)
            c.pop("slug", None)
            write_json(new_json, c)
            os.remove(old_json)
    _move_and_link(os.path.join(d, "fichas"), os.path.join(d, "notes"))
    _move_and_link(os.path.join(d, "notes", "sueltas"), os.path.join(d, "notes", "loose"))
    old_msgs, new_msgs = os.path.join(d, "mensajes.jsonl"), os.path.join(d, "messages.jsonl")
    if os.path.isfile(old_msgs) and not os.path.lexists(new_msgs):
        out = []
        with open(old_msgs, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    out.append(json.dumps(migrate_message(json.loads(line)), ensure_ascii=False))
                except ValueError:
                    continue
        write(new_msgs, "".join(x + "\n" for x in out))
        os.remove(old_msgs)


def _needs_migration() -> bool:
    old = os.path.join(config.DATA, "colmenas")
    if os.path.isdir(old) and not os.path.islink(old):
        return True
    if os.path.isdir(os.path.join(config.DATA, "papelera")) and not os.path.lexists(config.TRASH):
        return True
    try:
        names = os.listdir(config.HIVES)
    except OSError:
        return False
    for name in names:
        d = os.path.join(config.HIVES, name)
        if os.path.isfile(os.path.join(d, "colmena.json")) or os.path.isfile(os.path.join(d, "mensajes.jsonl")):
            return True
        for sub in (os.path.join(d, "fichas"), os.path.join(d, "notes", "sueltas")):
            if os.path.isdir(sub) and not os.path.islink(sub):
                return True
    return False


def migrate_data(force: bool = False) -> bool:
    """Brings a format-1 data folder up to format 2. Idempotent; runs at most once per process
    unless forced (any process may be the first one: the server, a hook, the CLI). True if it moved
    something."""
    global _migrated
    if _migrated and not force:
        return False
    _migrated = True
    if not _needs_migration():
        return False
    with lock():
        if not _needs_migration():
            return False
        old = os.path.join(config.DATA, "colmenas")
        if os.path.isdir(old) and not os.path.islink(old):
            if os.path.lexists(config.HIVES):              # both exist: bring over what is missing
                for name in os.listdir(old):
                    if not os.path.lexists(os.path.join(config.HIVES, name)):
                        os.rename(os.path.join(old, name), os.path.join(config.HIVES, name))
                if not os.listdir(old):
                    os.rmdir(old)
            _move_and_link(old, config.HIVES)
        papelera = os.path.join(config.DATA, "papelera")
        if os.path.isdir(papelera) and not os.path.lexists(config.TRASH):
            os.rename(papelera, config.TRASH)
        try:
            names = os.listdir(config.HIVES)
        except OSError:
            names = []
        for name in names:
            d = os.path.join(config.HIVES, name)
            if os.path.isdir(d) and not name.startswith("."):
                _migrate_hive_dir(d)
    return True


# ---------------------------------------------------------------- layout.json

_layout_lock = threading.Lock()


def migrate_layout(d: Any) -> Json:
    """{"format", "pos"} from whatever is on disk (or nothing)."""
    if not isinstance(d, dict):
        return {"format": LAYOUT_FORMAT, "pos": {}}
    if isinstance(d.get("formato"), int) and "format" not in d:     # format 1: “formato”
        d = {"format": d["formato"], "pos": d.get("pos")}
    if not isinstance(d.get("format"), int):     # no number: the bare positions (maybe even a hive
        d = {"format": 0, "pos": d}              # whose slug is “format”)
    pos = d.get("pos") if isinstance(d.get("pos"), dict) else {}
    pos = {k: v for k, v in pos.items() if isinstance(k, str) and isinstance(v, dict)}
    return {"format": max(int(d.get("format") or 0), LAYOUT_FORMAT), "pos": pos}


def layout() -> dict[str, dict[str, float]]:
    """Where things sit: {<slug>: {x, y, w?, h?} (a hive), s:<session>: {x, y} (a loose card on the
    board), c:<session>: {x, y} (a card inside its hive, relative to the hive)}."""
    return migrate_layout(read_json(config.LAYOUT))["pos"]


def _size(x: Any) -> float | None:
    """A width or height from the page: a number, or nothing."""
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def save_layout(put: dict | None = None, delete: Iterable[str] = ()) -> Json:
    with _layout_lock, lock():
        d = migrate_layout(read_json(config.LAYOUT))
        if d["format"] > LAYOUT_FORMAT:
            raise NewerFormat("layout.json was written by a newer Lienzo: update Lienzo")
        for k, v in (put or {}).items():
            if isinstance(k, str) and len(k) <= 60 and isinstance(v, dict):
                try:
                    e = {"x": round(float(v["x"]), 1), "y": round(float(v["y"]), 1)}
                except (KeyError, TypeError, ValueError):
                    continue
                # a hive also has a size (w, h): moving it without one keeps the one it had
                old = d["pos"].get(k) or {}
                for dim in ("w", "h"):
                    size = _size(v.get(dim))
                    size = _size(old.get(dim)) if size is None else size
                    if size is not None:
                        e[dim] = round(min(max(size, 0.0), 20000.0), 1)
                d["pos"][k] = e
        for k in delete or ():
            if isinstance(k, str):
                d["pos"].pop(k, None)
        d["format"] = LAYOUT_FORMAT
        write_json(config.LAYOUT, d)
    return {"ok": True}
