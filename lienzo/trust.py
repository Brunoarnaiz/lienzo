"""Claude Code's trust in a folder, so that sessions launched from the board don't stall.

The first time you open `claude` in a folder it asks whether you trust it, and records the answer in
~/.claude.json (projects[<folder>].hasTrustDialogAccepted). A background session (`claude --bg`)
can't ask: if the folder isn't recorded, it doesn't start. And in a git repo the question is about
the repo's root, so trusting the Desktop doesn't cover the projects inside it.

Launching or resuming a session from the board in a folder is answering “yes” to that question:
here it is recorded just like the CLI does, for the folder and for the root of its repo. Trusting a
folder means accepting what it brings (its .claude/settings.json, its hooks, its MCP servers): the
board says so in the launch dialog.

It is written carefully: read, change only that key, write to a temporary file and swap it in one
go (os.replace), with the same format and permissions. If the file can't be read, it isn't touched.
"""
import json
import os
import subprocess
from typing import Any

from . import config

EMPTY: dict[str, Any] = {"allowedTools": [], "mcpContextUris": [], "mcpServers": {}, "enabledMcpjsonServers": [],
                         "disabledMcpjsonServers": []}


def config_file():
    d = os.environ.get("CLAUDE_CONFIG_DIR")
    return os.path.join(d, ".claude.json") if d else os.path.join(config.HOME, ".claude.json")


def git_root(path):
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True, timeout=4, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None


def keys_for(path):
    """The keys Claude looks at for that folder: the folder itself and its repo's root, if it is one."""
    path = os.path.realpath(path)
    out = [path]
    root = git_root(path)
    if root and os.path.realpath(root) not in out:
        out.append(os.path.realpath(root))
    return out


def is_trusted(path):
    try:
        with open(config_file(), encoding="utf-8") as fh:
            projects = json.load(fh).get("projects") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return all((projects.get(c) or {}).get("hasTrustDialogAccepted") for c in keys_for(path))


def trust(path):
    """Records the folder (and its repo's root) as trusted. Returns the ones it changed."""
    if not os.path.isdir(path):
        raise ValueError("the folder %s does not exist" % path)
    file = config_file()
    try:
        with open(file, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as exc:
        raise ValueError("I can't read %s (%s): leaving it alone" % (config.tilde(file), exc)) from exc
    if not isinstance(data, dict):
        raise ValueError("%s doesn't have the expected shape: leaving it alone" % config.tilde(file))
    projects = data.setdefault("projects", {})
    changed = []
    for c in keys_for(path):
        p = projects.get(c)
        if not isinstance(p, dict):
            p = projects[c] = dict(EMPTY)
        if not p.get("hasTrustDialogAccepted"):
            p["hasTrustDialogAccepted"] = True
            changed.append(c)
    if not changed:
        return []
    os.makedirs(os.path.dirname(file), exist_ok=True)
    tmp = "%s.lienzo.%d.tmp" % (file, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    try:
        os.chmod(tmp, os.stat(file).st_mode & 0o777)
    except OSError:
        os.chmod(tmp, 0o600)
    os.replace(tmp, file)
    return changed
