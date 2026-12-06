"""Paths and settings. Everything can be changed through the environment (the tests do)."""
import os
import shutil
import subprocess

HOME = os.path.expanduser("~")


def xdg_dir(name, *defaults):
    """A user folder (DESKTOP, DOCUMENTS, DOWNLOAD…) in whatever language the system uses."""
    try:
        d = subprocess.run(["xdg-user-dir", name], capture_output=True, text=True, timeout=2, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        d = ""
    for c in (d, *(os.path.join(HOME, p) for p in defaults)):
        if c and c != HOME and os.path.isdir(c):
            return c
    return None


# The default folder for everything: new hives, new sessions and the folder picker.
DESKTOP = os.environ.get("LIENZO_DESKTOP") or xdg_dir("DESKTOP", "Desktop", "Escritorio") or HOME
PACKAGE = os.path.dirname(os.path.abspath(__file__))     # lienzo/: the code, the page and the templates
ROOT = os.path.dirname(PACKAGE)                          # where the package lives (the repo, or site-packages)

# Where Claude Code keeps its sessions (sessions/<pid>.json, jobs/<id>/state.json, projects/).
CLAUDE = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")

# Where Lienzo keeps its hives, notes and messages. Outside the repo: the code goes to git,
# what happens in your sessions does not.
DATA = os.environ.get("LIENZO_DATA") or os.environ.get("LIENZO_DATOS") or os.path.join(HOME, ".local", "state", "lienzo-v2")
HIVES = os.path.join(DATA, "hives")
TRASH = os.path.join(DATA, "trash")
LAYOUT = os.path.join(DATA, "layout.json")
LOG = os.path.join(DATA, "lienzo.log")

PORT = int(os.environ.get("LIENZO_PORT") or os.environ.get("LIENZO_PUERTO") or 7790)   # Lienzo v1 uses 7788: both can run

HOOK = os.path.join(PACKAGE, "hook.sh")
WEB = os.path.join(PACKAGE, "web")
TEMPLATES = os.path.join(PACKAGE, "templates")
COMMANDS = os.path.join(PACKAGE, "commands")
DESKTOP_IN = os.path.join(PACKAGE, "desktop", "lienzo-v2.desktop.in")
PID = os.path.join(DATA, "server.pid")


def _lienzo_bin():
    """The `lienzo` command with its full path (used by /hive, the brief and the desktop entry).
    In the repo, bin/lienzo; installed (pipx, uv tool), whatever it put on the PATH."""
    in_repo = os.path.join(ROOT, "bin", "lienzo")
    if os.path.isfile(in_repo):
        return in_repo
    return shutil.which("lienzo") or "lienzo"


LIENZO_BIN = _lienzo_bin()


def claude_bin():
    """The claude executable. A Lienzo started from the desktop may not have ~/.local/bin on its PATH."""
    return (os.environ.get("LIENZO_CLAUDE_BIN") or shutil.which("claude")
            or os.path.join(HOME, ".local", "bin", "claude"))


def tilde(path):
    path = str(path or "")
    return "~" + path[len(HOME):] if path == HOME or path.startswith(HOME + "/") else path
