"""Lienzo's folder picker: to choose where a hive or a session works without typing paths.

  listing(path)        the subfolders of `path` (the Desktop by default), with breadcrumbs to go
                       up and shortcuts (Desktop, Home, Documents, Downloads)
  new(parent, name)    creates a folder inside `parent`

Paths are shown “pretty”: “Desktop › my-app” instead of /home/<user>/Desktop/my-app.
"""
import os

from . import config

MAX_FOLDERS = 400

SHORTCUTS = (("Escritorio", lambda: config.DESKTOP),
             ("Carpeta personal", lambda: config.HOME),
             ("Documentos", lambda: config.xdg_dir("DOCUMENTS", "Documents", "Documentos")),
             ("Descargas", lambda: config.xdg_dir("DOWNLOAD", "Downloads", "Descargas")))


def normal(path):
    path = os.path.abspath(os.path.expanduser(str(path or "").strip() or config.DESKTOP))
    if not os.path.isdir(path):
        raise ValueError("esa carpeta ya no existe: %s" % pretty(path))
    return path


def pretty(path):
    """“Desktop › my-app”, “Home › projects”, or the path as is outside your home folder."""
    path = os.path.abspath(path)
    if path == config.HOME:
        return "Carpeta personal"
    if path == config.DESKTOP or path.startswith(config.DESKTOP + "/"):
        rest = os.path.relpath(path, config.DESKTOP)
        return "Escritorio" + ("" if rest == "." else " › " + rest.replace("/", " › "))
    if path.startswith(config.HOME + "/"):
        return " › ".join(os.path.relpath(path, config.HOME).split("/"))
    return path


def crumbs(path):
    """The steps to go up from `path`: inside your home folder they start at “Home”."""
    if path == config.HOME or path.startswith(config.HOME + "/"):
        out, current = [{"name": "Carpeta personal", "path": config.HOME}], config.HOME
        parts = [] if path == config.HOME else os.path.relpath(path, config.HOME).split("/")
    else:
        out, current = [{"name": "Computer", "path": "/"}], "/"
        parts = [p for p in path.split("/") if p]
    for p in parts:
        current = os.path.join(current, p)
        out.append({"name": "Escritorio" if current == config.DESKTOP else p, "path": current})
    return out


def listing(path=None, hidden=False):
    path = normal(path)
    found = []
    try:
        with os.scandir(path) as it:
            for e in it:
                if not hidden and e.name.startswith("."):
                    continue
                try:
                    if not e.is_dir():
                        continue
                except OSError:
                    continue
                found.append({"name": e.name, "path": e.path,
                              "project": os.path.exists(os.path.join(e.path, ".git"))})
    except PermissionError:
        raise ValueError("no tienes permiso para ver qué hay en %s" % pretty(path)) from None
    found.sort(key=lambda c: c["name"].lower())
    shortcuts: list[dict[str, str]] = []
    for name, where in SHORTCUTS:
        d = where()
        if d and os.path.isdir(d) and all(a["path"] != d for a in shortcuts):
            shortcuts.append({"name": name, "path": d})
    parent = os.path.dirname(path)
    return {"path": path, "name": pretty(path), "crumbs": crumbs(path), "up": parent if parent != path else None,
            "folders": found[:MAX_FOLDERS], "more": max(0, len(found) - MAX_FOLDERS), "shortcuts": shortcuts,
            "project": os.path.exists(os.path.join(path, ".git"))}


def new(parent, name):
    parent = normal(parent)
    name = " ".join(str(name or "").split())
    if not name or name in (".", "..") or "/" in name or name.startswith(".") or len(name) > 120:
        raise ValueError("ese nombre no vale para una carpeta (sin «/» y sin empezar por punto)")
    path = os.path.join(parent, name)
    if os.path.exists(path):
        raise ValueError("ya hay algo llamado «%s» en %s" % (name, pretty(parent)))
    try:
        os.mkdir(path)
    except OSError as exc:
        raise ValueError("no pude crearla: %s" % exc.strerror) from exc
    return {"ok": True, "path": path, "name": pretty(path)}
