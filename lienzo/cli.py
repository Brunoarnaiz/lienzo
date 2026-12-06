"""The command line: `bin/lienzo <command>`. With no arguments, it opens the board."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from typing import Any

from . import VERSION, config, hives, launch, sessions

HELP = """\
lienzo v%s — hives of Claude Code sessions, each one with its own notes

  lienzo [open] [--tab | --no-browser] starts the server if it isn't running and opens the board in its own
                                       app window (a Chromium-based browser), or in a browser tab
  lienzo server [--port N]             the server, in the foreground
  lienzo stop                          stops the background server

  lienzo hives                         lists the hives and their sessions
  lienzo new <name> [--folder D]       creates a hive (D: the default folder of its sessions)
  lienzo launch <hive> <name> [--folder D] [--model M] [--permissions P] [task…]
                                       opens a background session in the hive

  From inside a Claude session (the /hive command uses these):
  lienzo join <hive>                   puts this session in the hive (creating it if needed)
  lienzo leave                         takes it out of its hive
  lienzo teammates                     its notes and its teammates, up to date

  lienzo install                       the /hive command in ~/.claude/commands and the “Lienzo V2” desktop entry
  lienzo hook-all | unhook-all         (optional) global hooks: sessions opened by hand also hear about
                                       new teammates, follow the wires and leave their messages on the board
""" % VERSION


def url(port=None):
    return "http://127.0.0.1:%d/" % (port or config.PORT)


def server_running(port=None):
    try:
        with urllib.request.urlopen(url(port) + "web/icon.svg", timeout=1.5) as r:
            return r.headers.get("Server", "").startswith("lienzo-v2")
    except OSError:
        return False


# Browsers that can open a page as an app: its own window, no tabs or address bar, its own icon.
APP_BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser",
                "microsoft-edge", "vivaldi")


def open_window(address, tab=False):
    """The board as a desktop app (`--app=` of a Chromium-based browser); a normal tab otherwise.
    LIENZO_BROWSER picks the browser (a Chromium-based one gets the app window too)."""
    browser = None if tab else next(filter(None, (shutil.which(b) for b in
                                                   filter(None, (os.environ.get("LIENZO_BROWSER"), *APP_BROWSERS)))), None)
    argv = [browser, "--app=" + address, "--class=lienzo-v2"] if browser else ["xdg-open", address]
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        print("open %s in your browser" % address)


def cmd_open(args):
    if not server_running():
        os.makedirs(config.DATA, exist_ok=True)
        log = open(os.path.join(config.DATA, "server.log"), "a")     # noqa: SIM115 — the server keeps it
        env = launch.env()
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [config.ROOT, env.get("PYTHONPATH")]))
        subprocess.Popen([sys.executable, "-m", "lienzo", "server"], stdout=log, stderr=log,
                         stdin=subprocess.DEVNULL, start_new_session=True, cwd=config.HOME, env=env)
        for _ in range(40):
            if server_running():
                break
            time.sleep(0.15)
        else:
            print("the server doesn't start: see %s" % config.tilde(os.path.join(config.DATA, "server.log")))
            return 1
    print(url())
    if not args.no_browser:
        open_window(url(), tab=args.tab)
    return 0


def cmd_stop(_args):
    """Stops the server that wrote down its pid when it started (server.pid, or servidor.pid before
    0.6.0) and, just in case, one from before 0.5.0, started as `bin/lienzo servidor`, which didn't."""
    stopped = False
    for pid_file in (config.PID, os.path.join(config.DATA, "servidor.pid")):
        try:
            with open(pid_file) as fh:
                pid = int(fh.read().split()[0])
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                is_it = b"lienzo" in fh.read()
            if is_it:
                os.kill(pid, 15)
                stopped = True
        except (OSError, ValueError, IndexError):
            pass
    old = os.path.join(config.ROOT, "bin", "lienzo")
    if subprocess.run(["pkill", "-f", "%s servidor" % old], capture_output=True, check=False).returncode == 0:
        stopped = True
    print("stopped" if stopped else "it wasn't running")
    return 0


def cmd_hives(_args):
    ses = sessions.all()
    cs = hives.list_hives()
    if not cs:
        print("no hives yet: lienzo new <name>")
    for c in cs:
        print("⬡ %s  (%s · %s)" % (c["name"], c["slug"], config.tilde(c["folder"])))
        for sid, reg in c["sessions"].items():
            s = ses.get(sid) or {}
            print("   · %-28s %-12s %s" % (s.get("name") or reg.get("name"), s.get("state") or "closed",
                                         config.tilde(hives.notes_path(c, sid))))
    return 0


def cmd_new(args):
    c = hives.create(" ".join(args.name), args.folder)
    print("hive “%s” created (%s)" % (c["name"], c["slug"]))
    return 0


def cmd_launch(args):
    c = hives.resolve(args.hive)
    if not c:
        raise ValueError("there is no hive “%s”" % args.hive)
    r = launch.launch(c["slug"], args.name, args.folder, " ".join(args.task), args.model, args.permissions)
    print("“%s” in the background in “%s” · claude attach %s" % (r["name"], c["name"], r["job"]))
    return 0


def _me():
    me = sessions.own()
    if not me:
        raise ValueError("this runs from inside a Claude Code session (e.g. with /hive)")
    return me


def cmd_join(args):
    name = " ".join(args.hive).strip()
    if not name:
        raise ValueError("which hive? /hive <name>")
    me = _me()
    c = hives.resolve(name) or hives.create(name, me["cwd"])
    hives.add(c["slug"], me["id"], name=me.get("name"), cwd=me["cwd"], origin="/hive")
    c = hives.load(c["slug"]) or c
    ses = sessions.all()
    hives.remember_signature(c["slug"], me["id"], hives.signature(c, me["id"], ses))
    print(hives.brief(c, me["id"], ses))
    return 0


def cmd_leave(_args):
    me = _me()
    c = hives.of_session(me["id"])
    if not c:
        raise ValueError("this session is not in any hive")
    hives.remove(me["id"])
    print("out of the hive “%s”" % c["name"])
    return 0


def cmd_teammates(_args):
    me = _me()
    c = hives.of_session(me["id"])
    if not c:
        raise ValueError("this session is not in any hive: /hive <name>")
    print(hives.brief(c, me["id"]))
    return 0


def _write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, mode)


def cmd_install(_args):
    with open(os.path.join(config.COMMANDS, "hive.md"), encoding="utf-8") as fh:
        cmd = fh.read().replace("__LIENZO__", config.LIENZO_BIN)
    target = os.path.join(config.CLAUDE, "commands", "hive.md")
    _write(target, cmd)
    print("/hive command → %s" % config.tilde(target))
    # the /colmena command of older versions called `lienzo unirse`, which no longer exists
    old = os.path.join(config.CLAUDE, "commands", "colmena.md")
    try:
        with open(old, encoding="utf-8") as fh:
            if "%s unirse" % config.LIENZO_BIN in fh.read():
                os.remove(old)
                print("old /colmena command removed (it is /hive now)")
    except OSError:
        pass
    with open(config.DESKTOP_IN, encoding="utf-8") as fh:
        desk = fh.read().replace("__LIENZO__", config.LIENZO_BIN).replace("__ICON__", os.path.join(config.WEB, "icon.svg"))
    apps = os.path.join(config.HOME, ".local", "share", "applications", "lienzo-v2.desktop")
    _write(apps, desk, 0o755)
    print("applications menu → %s" % config.tilde(apps))
    desktop = next((d for d in (config.DESKTOP, os.path.join(config.HOME, "Desktop"), os.path.join(config.HOME, "Escritorio"))
                    if d != config.HOME and os.path.isdir(d)), None)
    if desktop:
        shortcut = os.path.join(desktop, "Lienzo_V2.desktop")
        _write(shortcut, desk, 0o755)
        subprocess.run(["gio", "set", shortcut, "metadata::trusted", "true"], capture_output=True, check=False)
        print("desktop shortcut → %s" % config.tilde(shortcut))
    return 0


EVENTS = (("SessionStart", None), ("UserPromptSubmit", None), ("PreToolUse", "SendMessage"),
          ("PostToolUse", "SendMessage"))


def _global_settings():
    path = os.path.join(config.CLAUDE, "settings.json")
    if not os.path.exists(path):
        return path, {}
    return path, sessions.read_json(path)       # None if it can't be read: then it isn't touched


def cmd_hook_all(args, remove=False):
    path, data = _global_settings()
    if not isinstance(data, dict):
        raise ValueError("%s is not a JSON object: leaving it alone" % path)
    hooks = data.setdefault("hooks", {})
    for event, matcher in EVENTS:
        entries = [h for h in hooks.get(event, []) if config.HOOK not in json.dumps(h)]
        if not remove:
            h: dict[str, Any] = {"hooks": [{"type": "command", "command": "bash %s %s" % (hives._q(config.HOOK), event),
                                            "timeout": 15}]}
            if matcher:
                h["matcher"] = matcher
            entries.append(h)
        if entries:
            hooks[event] = entries
        else:
            hooks.pop(event, None)
    tmp = path + ".lienzo.tmp"
    _write(tmp, json.dumps(data, ensure_ascii=False, indent=2) + "\n", 0o600)
    os.replace(tmp, path)
    print(("global hooks removed from %s" if remove else "global hooks set in %s") % config.tilde(path))
    return 0


def entry():
    """The installed `lienzo` command (pyproject: [project.scripts])."""
    sys.exit(main(sys.argv[1:]))


def main(argv):
    p = argparse.ArgumentParser(prog="lienzo", add_help=False)
    sub = p.add_subparsers(dest="cmd")
    o = sub.add_parser("open")
    o.add_argument("--no-browser", action="store_true")
    o.add_argument("--tab", action="store_true")
    s = sub.add_parser("server")
    s.add_argument("--port", type=int)
    sub.add_parser("stop")
    sub.add_parser("hives")
    n = sub.add_parser("new")
    n.add_argument("name", nargs="+")
    n.add_argument("--folder")
    la = sub.add_parser("launch")
    la.add_argument("hive")
    la.add_argument("name")
    la.add_argument("task", nargs="*")
    la.add_argument("--folder")
    la.add_argument("--model")
    la.add_argument("--permissions", choices=[x for x in launch.PERMISSIONS if x])
    j = sub.add_parser("join")
    j.add_argument("hive", nargs="*")
    sub.add_parser("leave")
    sub.add_parser("teammates")
    sub.add_parser("install")
    sub.add_parser("hook-all")
    sub.add_parser("unhook-all")
    for h in ("help", "-h", "--help"):
        if h in argv:
            print(HELP)
            return 0
    # the task of `launch` may come after the options: whatever is left over is the task
    args, rest = p.parse_known_args(argv or ["open"])
    if args.cmd == "launch":
        args.task += rest
    elif rest:
        p.error("I don't understand: %s" % " ".join(rest))
    if args.cmd == "open" and not hasattr(args, "no_browser"):
        args.no_browser = False
        args.tab = False
    try:
        if args.cmd == "server":
            from . import server     # noqa: PLC0415 — only needed here
            return server.serve(args.port)
        fn = {"open": cmd_open, "stop": cmd_stop, "hives": cmd_hives, "new": cmd_new,
              "launch": cmd_launch, "join": cmd_join, "leave": cmd_leave, "teammates": cmd_teammates,
              "install": cmd_install, "hook-all": cmd_hook_all,
              "unhook-all": lambda a: cmd_hook_all(a, remove=True)}[args.cmd]
        return fn(args)
    except ValueError as exc:
        print(("COULD NOT JOIN: %s" if args.cmd == "join" else "error: %s") % exc)
        return 1
