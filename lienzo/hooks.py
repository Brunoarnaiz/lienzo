"""The hooks of the sessions of a hive. hook.sh (next to this file) calls them with the event's JSON on stdin.

  SessionStart [hive]     the session puts itself in its hive (if the hive is in the command: the
                          ones launched from the board) and gets its role: its notes and its
                          teammates. Also when resumed and after compacting, which is when it forgets.
  UserPromptSubmit        if its teammates changed since last time (someone joins, leaves, closes
                          or opens), it is told the new list. And if the person talks about its
                          notes, its md or writing something down, it is reminded which md is its own.
  PreToolUse              (matcher SendMessage) if the hive has wires and the recipient is a session
                          of the hive with no wire to this one, it doesn't let it through and says
                          why. If the name belongs to several sessions and any of them is like that,
                          it doesn't either: write to the exact address (uds:…) of the one you want.
  PostToolUse             (matcher SendMessage) logs the message in the hive's messages.jsonl: the
                          board draws who talks to whom.

A hook never breaks a session: any failure exits 0 without a word (and goes to lienzo.log).
"""
import json
import re
import sys
import time
import traceback

from . import config, hives, sessions
from .store import Json


def context(event: str, text: str) -> Json:
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def session_start(data: Json, slug: str | None = None) -> Json | None:
    sid = str(data.get("session_id") or "")
    if not sid:
        return None
    c = hives.of_session(sid)
    if not c and slug and hives.load(slug):
        hives.add(slug, sid, cwd=data.get("cwd"), origin="hook")
        c = hives.load(slug)
    if not c:
        return None
    ses = sessions.all()
    hives.remember_signature(c["slug"], sid, hives.signature(c, sid, ses))
    return context("SessionStart", hives.brief(c, sid, ses))


# The person talks about this session's notes: “write it in your notes”, “put it in your md”, “note
# that down”… The person may write in Spanish too: “apúntalo en tu ficha”, “ponlo en tu md”, “anota…”.
TALKS_ABOUT_NOTES = re.compile(
    r"\b(notes?|md|markdown|jot\w*|write\s+(it\s+|that\s+|this\s+)?down|note\s+(it\s+|that\s+|this\s+)?down"
    r"|fichas?|apunta\w*|an[oó]ta\w*|ap[uú]nta\w*|lienzo|board)\b|\.md\b",
    re.IGNORECASE)


def user_prompt_submit(data: Json) -> Json | None:
    sid = str(data.get("session_id") or "")
    c = hives.of_session(sid) if sid else None
    if not c:
        return None
    parts = []
    ses = sessions.all()
    new = hives.signature(c, sid, ses)
    if new != (c["sessions"][sid].get("signature") or ""):
        hives.remember_signature(c["slug"], sid, new)
        parts.append("Your hive “%s” has changed. Your teammates now:\n\n%s"
                     % (c["name"], hives.teammate_list(c, sid, ses)))
    if parts or TALKS_ABOUT_NOTES.search(str(data.get("prompt") or "")):
        parts.append("Your notes on the board (your md) are `%s`. If the person asks you to write, note down or "
                     "put something “in your notes” or “in your md” (in Spanish: “en tu ficha”, “en tu md”), "
                     "that is where it goes: edit that file (don't create another one)."
                     % hives.notes_path(c, sid))
    return context("UserPromptSubmit", "\n\n".join(parts)) if parts else None


def _to(inp: Json) -> str:
    return inp.get("to") or inp.get("recipient") or inp.get("target") or ""


def pre_tool_use(data: Json) -> Json | None:
    """Wires rule: a hive teammate with no wire can't be written to. Whoever is not in the hive (its
    subagents, your other sessions) is left alone: that is none of the board's business."""
    if data.get("tool_name") != "SendMessage":
        return None
    sid = str(data.get("session_id") or "")
    c = hives.of_session(sid) if sid else None
    if not c or not hives.wires(c):
        return None
    ses = sessions.all()
    to = _to(data.get("tool_input") or {})
    candidates = [o for o in hives.recipients(to, ses, c) if o != sid]
    unwired = [o for o in candidates if o in c["sessions"] and not hives.can_talk(c, sid, o)]
    if not unwired:
        return None
    name = lambda o: (ses.get(o) or {}).get("name") or c["sessions"][o].get("name") or o[:8]
    if len(candidates) > 1:            # the name belongs to several: there is no knowing which one it would reach
        reason = ("There are %d sessions called “%s” and you have no wire to some of them in the hive “%s”, "
                  "so a message by name alone is not let through. Write to the exact address (uds:…) "
                  "of the one you want. Your teammates now:\n\n%s"
                  % (len(candidates), str(to).strip(), c["name"], hives.teammate_list(c, sid, ses)))
    else:
        reason = ("In the hive “%s” sessions talk through wires and you have no wire to “%s”, so you can't "
                  "write to it. Your teammates now:\n\n%s\n\nIf you really need it, ask the person to lay "
                  "a wire on the board."
                  % (c["name"], name(unwired[0]), hives.teammate_list(c, sid, ses)))
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def post_tool_use(data: Json) -> None:
    if data.get("tool_name") != "SendMessage":
        return None
    sid = str(data.get("session_id") or "")
    inp = data.get("tool_input") or {}
    to = _to(inp)
    text = inp.get("message") or inp.get("content") or inp.get("text") or ""
    if isinstance(text, (dict, list)):
        text = json.dumps(text, ensure_ascii=False)
    if sid and to:
        hives.record_message(sid, to, text)
    return None


def main(argv: list[str]) -> int:
    event = argv[0] if argv else ""
    try:
        data = json.loads(sys.stdin.read() or "{}")
        if event == "SessionStart":
            out = session_start(data, argv[1] if len(argv) > 1 else None)
        elif event == "UserPromptSubmit":
            out = user_prompt_submit(data)
        elif event == "PreToolUse":
            out = pre_tool_use(data)
        elif event == "PostToolUse":
            post_tool_use(data)
            out = None
        else:
            out = None
        if out:
            sys.stdout.write(json.dumps(out, ensure_ascii=False))
    except Exception:                                  # noqa: BLE001 — never breaks the session
        try:
            with open(config.LOG, "a", encoding="utf-8") as fh:
                fh.write("%s hook %s\n%s\n" % (time.strftime("%F %T"), event, traceback.format_exc()))
        except OSError:
            pass
    return 0
