"""Lienzo v2 tests. Everything in temporary folders: a fake ~/.claude, fake data and a fake `claude`.
They don't touch your sessions or launch any real one.

  python3 -m unittest discover -s tests -v
"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout

from helpers import (CLAUDE, DESKTOP, PROJECT, ROOT, TMP, calls, closed_job, fake_claude, live_session,  # noqa: F401
                     reset, run_hook, sid)
from lienzo import cli, config, folders, hives, hooks, launch, server, sessions, store, trust


class Base(unittest.TestCase):
    def setUp(self):
        reset()


class TestSessions(Base):
    def test_reads_processes_and_jobs(self):
        live_session(1, "api", status="busy")
        closed_job(3, "old")
        everything = sessions.all()
        self.assertEqual(everything[sid(1)]["name"], "api")
        self.assertEqual(everything[sid(1)]["state"], "working")
        self.assertEqual(everything[sid(1)]["address"], "uds:/run/test/1.sock")
        self.assertEqual(everything[sid(3)]["state"], "done")
        self.assertIsNone(everything[sid(3)]["address"])

    def test_spare_and_dead_ones_dont_count(self):
        os.makedirs(os.path.join(CLAUDE, "sessions"))
        with open(os.path.join(CLAUDE, "sessions", "1.json"), "w") as fh:
            json.dump({"pid": os.getpid(), "sessionId": sid(9), "spare": True}, fh)
        with open(os.path.join(CLAUDE, "sessions", "2.json"), "w") as fh:
            json.dump({"pid": 99999999, "sessionId": sid(8)}, fh)
        self.assertEqual(sessions.all(), {})


class TestHives(Base):
    def test_create_and_errors(self):
        c = hives.create("My Project Ñandú", PROJECT)
        self.assertEqual(c["slug"], "my-project-nandu")
        self.assertTrue(os.path.exists(hives.settings_path(c["slug"])))
        with self.assertRaises(ValueError):
            hives.create("my project ñandú", PROJECT)
        with self.assertRaises(ValueError):
            hives.create("other", os.path.join(TMP, "does-not-exist"))
        with self.assertRaises(ValueError):
            hives.create("!!!")

    def test_add_creates_notes_and_moving_takes_them_along(self):
        live_session(1, "api")
        hives.create("one", PROJECT)
        hives.create("two", PROJECT)
        hives.add("one", sid(1))
        c = hives.load("one")
        text = hives.read_notes(c, sid(1))
        self.assertIn("# api", text)
        self.assertIn("Hive **one**", text)
        hives.write_notes(sid(1), "# api\n\nmy status")
        hives.add("two", sid(1))
        self.assertNotIn(sid(1), hives.load("one")["sessions"])
        self.assertEqual(hives.read_notes(hives.load("two"), sid(1)), "# api\n\nmy status")

    def test_remove_keeps_the_notes_and_coming_back_restores_them(self):
        live_session(1, "api")
        hives.create("one", PROJECT)
        hives.add("one", sid(1))
        hives.write_notes(sid(1), "mine")
        hives.remove(sid(1))
        self.assertIsNone(hives.of_session(sid(1)))
        hives.add("one", sid(1))
        self.assertEqual(hives.read_notes(hives.load("one"), sid(1)), "mine")

    def test_delete_goes_to_the_trash(self):
        hives.create("one", PROJECT)
        r = hives.delete("one")
        self.assertTrue(os.path.exists(os.path.join(r["trash"], "hive.json")))
        self.assertIsNone(hives.load("one"))

    def test_odd_slug_stays_inside_the_folder(self):
        self.assertIsNone(hives.load("../.."))
        with self.assertRaises(ValueError):
            hives.add("one", "../../etc")

    def test_board_state(self):
        live_session(1, "api")
        live_session(2, "loose", bg=False)
        hives.create("one", PROJECT)
        hives.add("one", sid(1))
        st = hives.board_state()
        self.assertEqual([s["name"] for s in st["hives"][0]["sessions"]], ["api"])
        self.assertIn("# api", st["hives"][0]["sessions"][0]["notes"])
        self.assertEqual([s["name"] for s in st["loose"]], ["loose"])


class TestHooks(Base):
    def test_session_start_joins_and_gets_its_role(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        hives.create("one", PROJECT)
        hives.add("one", sid(2))
        out = run_hook("SessionStart", {"session_id": sid(1), "cwd": PROJECT}, "one")
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("hive “one”", ctx)
        self.assertIn("uds:/run/test/2.sock", ctx)
        self.assertIn(hives.notes_path(hives.load("one"), sid(1)), ctx)
        self.assertIn(sid(1), hives.load("one")["sessions"])

    def test_outside_a_hive_says_nothing(self):
        self.assertIsNone(run_hook("SessionStart", {"session_id": sid(1)}))
        self.assertIsNone(run_hook("UserPromptSubmit", {"session_id": sid(1)}))

    def test_user_prompt_only_speaks_up_when_teammates_change(self):
        live_session(1, "api")
        hives.create("one", PROJECT)
        run_hook("SessionStart", {"session_id": sid(1)}, "one")
        self.assertIsNone(run_hook("UserPromptSubmit", {"session_id": sid(1)}))
        live_session(2, "front", bg=False)
        hives.add("one", sid(2))
        out = run_hook("UserPromptSubmit", {"session_id": sid(1)})
        self.assertIn("front", out["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(run_hook("UserPromptSubmit", {"session_id": sid(1)}))

    def test_post_tool_use_logs_the_message(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        hives.create("one", PROJECT)
        hives.add("one", sid(1))
        hives.add("one", sid(2))
        run_hook("PostToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                 "tool_input": {"to": "uds:/run/test/2.sock", "message": "which endpoint do you use?"}})
        run_hook("PostToolUse", {"session_id": sid(2), "tool_name": "SendMessage",
                                 "tool_input": {"to": "api", "message": "POST /x"}})
        ms = hives.messages("one")
        self.assertEqual([(m["from"], m["to"]) for m in ms], [(sid(1), sid(2)), (sid(2), sid(1))])
        self.assertEqual(ms[1]["recipient"], "api")

    def three_with_one_wire(self):
        """api (1) and front (2) alive; docs (3) closed. One wire: api—docs."""
        live_session(1, "api")
        live_session(2, "front", bg=False)
        hives.create("one", PROJECT)
        for n, name in ((1, None), (2, None), (3, "docs")):
            hives.add("one", sid(n), name=name)
        hives.connect("one", sid(3), sid(1))
        return hives.load("one")

    def test_without_wires_everybody_talks_to_everybody(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        hives.create("one", PROJECT)
        hives.add("one", sid(1))
        hives.add("one", sid(2))
        c = hives.load("one")
        self.assertTrue(hives.can_talk(c, sid(1), sid(2)))
        self.assertIsNone(run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                                  "tool_input": {"to": "front", "message": "hi"}}))

    def test_with_wires_only_wired_sessions_talk(self):
        c = self.three_with_one_wire()
        self.assertEqual(hives.wires(c), [sorted([sid(1), sid(3)])])
        self.assertEqual([p["name"] for p in hives.teammates(c, sid(1))], ["docs"])
        self.assertEqual(hives.teammates(c, sid(2)), [])
        self.assertIn("you have none", hives.teammate_list(c, sid(2)))
        self.assertIn("through wires", hives.teammate_list(c, sid(1)))

    def test_pre_tool_use_blocks_without_a_wire_and_lets_the_rest_through(self):
        self.three_with_one_wire()
        out = run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                      "tool_input": {"to": "uds:/run/test/2.sock", "message": "hi"}})
        h = out["hookSpecificOutput"]
        self.assertEqual((h["hookEventName"], h["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertIn("“front”", h["permissionDecisionReason"])
        # whoever isn't in the hive (a subagent, another session of yours) is left alone
        self.assertIsNone(run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                                  "tool_input": {"to": "a-subagent", "message": "x"}}))
        self.assertIsNone(run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "Bash",
                                                  "tool_input": {"command": "ls"}}))

    def test_a_new_wire_is_told_to_the_session(self):
        c = self.three_with_one_wire()
        hives.remember_signature("one", sid(2), hives.signature(c, sid(2)))
        hives.connect("one", sid(2), sid(1))
        out = run_hook("UserPromptSubmit", {"session_id": sid(2)})
        self.assertIn("“api”", out["hookSpecificOutput"]["additionalContext"])

    def test_wires_only_inside_the_hive_and_they_leave_with_the_session(self):
        self.three_with_one_wire()
        hives.create("two", PROJECT)
        hives.add("two", sid(4), name="other")
        with self.assertRaises(ValueError) as cm:
            hives.connect("one", sid(1), sid(4))
        self.assertIn("misma colmena", str(cm.exception))
        with self.assertRaises(ValueError):
            hives.connect("one", sid(1), sid(1))
        hives.connect("one", sid(1), sid(3))                # repeated: no duplicate
        self.assertEqual(len(hives.wires(hives.load("one"))), 1)
        hives.add("two", sid(3))                            # it moves: its wire doesn't travel
        self.assertEqual(hives.wires(hives.load("one")), [])
        hives.connect("one", sid(1), sid(2))
        hives.remove(sid(2))                                # it leaves: its wire doesn't stay either
        self.assertEqual(hives.wires(hives.load("one")), [])
        hives.connect("two", sid(3), sid(4))
        hives.disconnect("two", sid(4), sid(3))
        self.assertEqual(hives.wires(hives.load("two")), [])

    def test_settings_carry_the_wires_hook(self):
        hives.create("one", PROJECT)
        with open(hives.write_settings("one")) as fh:
            hooks_ = json.load(fh)["hooks"]
        self.assertEqual(hooks_["PreToolUse"][0]["matcher"], "SendMessage")
        self.assertIn("PreToolUse", hooks_["PreToolUse"][0]["hooks"][0]["command"])

    def test_a_broken_hook_breaks_nothing(self):
        sys.stdin = io.StringIO("this is not json")
        try:
            self.assertEqual(hooks.main(["SessionStart"]), 0)
        finally:
            sys.stdin = sys.__stdin__

    def test_the_real_hook_sh(self):
        live_session(1, "api")
        hives.create("one", PROJECT)
        r = subprocess.run([config.HOOK, "SessionStart", "one"], input=json.dumps({"session_id": sid(1)}),
                           capture_output=True, text=True, timeout=20, check=False)
        self.assertEqual(r.returncode, 0)
        self.assertIn("hive “one”", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])


class TestStore(Base):
    """The file formats: old ones are brought up to date and a newer Lienzo's are never overwritten."""

    def test_hive_without_format_is_brought_up_to_date(self):
        d = hives.hive_dir("old")
        os.makedirs(d)
        with open(os.path.join(d, "hive.json"), "w") as fh:
            json.dump({"format": 0, "name": "old", "folder": PROJECT, "sessions": {sid(1): {"name": "api"}, "x": "broken"}}, fh)
        c = hives.load("old")
        self.assertEqual((c["format"], c["wires"], list(c["sessions"])), (store.HIVE_FORMAT, [], [sid(1)]))
        server.upgrade()
        with open(os.path.join(d, "hive.json")) as fh:
            self.assertEqual(json.load(fh)["format"], store.HIVE_FORMAT)
        self.assertTrue(os.path.exists(hives.settings_path("old")))

    def test_a_newer_lienzos_hive_is_not_overwritten(self):
        hives.create("one", PROJECT)
        path = os.path.join(hives.hive_dir("one"), "hive.json")
        with open(path) as fh:
            c = json.load(fh)
        c["format"] = store.HIVE_FORMAT + 1
        c["something_new"] = True
        with open(path, "w") as fh:
            json.dump(c, fh)
        self.assertEqual(hives.load("one")["name"], "one")          # it is read
        with self.assertRaises(store.NewerFormat):
            hives.rename("one", "other")                            # but not overwritten
        with open(path) as fh:
            self.assertTrue(json.load(fh)["something_new"])

    def test_old_bare_layout_is_understood(self):
        os.makedirs(config.DATA, exist_ok=True)
        with open(config.LAYOUT, "w") as fh:
            json.dump({"one": {"x": 1, "y": 2}, "format": {"x": 3, "y": 4}}, fh)   # “format”: a hive
        self.assertEqual(store.layout(), {"one": {"x": 1, "y": 2}, "format": {"x": 3, "y": 4}})
        store.save_layout({"s:" + sid(1): {"x": 5, "y": 6}}, delete=["one"])
        with open(config.LAYOUT) as fh:
            d = json.load(fh)
        self.assertEqual(d["format"], store.LAYOUT_FORMAT)
        self.assertEqual(set(d["pos"]), {"format", "s:" + sid(1)})

    def test_format_1_layout_is_understood(self):
        os.makedirs(config.DATA, exist_ok=True)
        with open(config.LAYOUT, "w") as fh:
            json.dump({"formato": 1, "pos": {"one": {"x": 1, "y": 2}}}, fh)
        self.assertEqual(store.layout(), {"one": {"x": 1, "y": 2}})

    def test_what_changes_is_read_again(self):
        live_session(1, "api", bg=False)
        self.assertEqual(sessions.all()[sid(1)]["name"], "api")
        path = os.path.join(CLAUDE, "sessions", "%d.json" % os.getpid())
        with open(path) as fh:
            d = json.load(fh)
        d["name"] = "another-longer-one"
        with open(path, "w") as fh:
            json.dump(d, fh)
        self.assertEqual(sessions.all()[sid(1)]["name"], "another-longer-one")

    def test_several_jobs_of_one_session_the_live_one_wins(self):
        live_session(1, "api")                   # its process says jobId = sid(1)[:8]
        old = os.path.join(CLAUDE, "jobs", "aaaa0000")
        os.makedirs(old)
        with open(os.path.join(old, "state.json"), "w") as fh:
            json.dump({"sessionId": sid(1), "name": "api", "state": "stopped", "updatedAt": 9999999999999}, fh)
        s = sessions.all()[sid(1)]
        self.assertEqual((s["job"], s["state"]), (sid(1)[:8], "idle"))


class TestMigration(Base):
    """A format-1 data folder (0.5.0, in Spanish) becomes format 2, leaving symlinks at the old names."""

    def old_data(self):
        old = os.path.join(config.DATA, "colmenas", "uno")
        os.makedirs(os.path.join(old, "fichas", "sueltas"))
        with open(os.path.join(old, "colmena.json"), "w") as fh:
            json.dump({"formato": 1, "nombre": "Uno", "slug": "uno", "carpeta": PROJECT, "creada": 1.0,
                       "sesiones": {sid(1): {"nombre": "api", "cwd": PROJECT, "desde": 2.0, "origen": "lanzada",
                                             "ficha": "fichas/api-%s.md" % sid(1)[:8], "firma": "x",
                                             "enganche": {"pid": 1, "t": 1}},
                                    sid(2): {"nombre": "docs", "ficha": "fichas/docs-%s.md" % sid(2)[:8]}},
                       "cables": [[sid(1), sid(2)]]}, fh)
        with open(os.path.join(old, "fichas", "api-%s.md" % sid(1)[:8]), "w") as fh:
            fh.write("# api\n\nmy notes")
        with open(os.path.join(old, "fichas", "sueltas", "front-00000003.md"), "w") as fh:
            fh.write("# front")
        with open(os.path.join(old, "mensajes.jsonl"), "w") as fh:
            fh.write(json.dumps({"t": 3.0, "de": sid(1), "a": sid(2), "para": "docs", "texto": "hi"}) + "\n")
        os.makedirs(os.path.join(config.DATA, "papelera", "vieja"))
        with open(config.LAYOUT, "w") as fh:
            json.dump({"formato": 1, "pos": {"uno": {"x": 1, "y": 2}}}, fh)
        return old

    def test_format_1_folder_becomes_format_2(self):
        self.old_data()
        store.forget()
        c = hives.load("uno")                                       # any first access migrates
        self.assertEqual((c["format"], c["name"], c["folder"], c["wires"]), (2, "Uno", PROJECT, [[sid(1), sid(2)]]))
        reg = c["sessions"][sid(1)]
        self.assertEqual(reg, {"name": "api", "cwd": PROJECT, "since": 2.0, "origin": "launched",
                               "notes": "notes/api-%s.md" % sid(1)[:8], "signature": "x"})
        self.assertEqual(hives.read_notes(c, sid(1)), "# api\n\nmy notes")
        self.assertEqual(hives.messages("uno"), [{"t": 3.0, "from": sid(1), "to": sid(2), "recipient": "docs", "text": "hi"}])
        d = hives.hive_dir("uno")
        self.assertEqual(sorted(os.listdir(d)), ["fichas", "hive.json", "messages.jsonl", "notes"])
        # the old names still lead to the same place (running sessions know those paths)
        self.assertTrue(os.path.islink(os.path.join(config.DATA, "colmenas")))
        self.assertTrue(os.path.islink(os.path.join(d, "fichas")))
        with open(os.path.join(config.DATA, "colmenas", "uno", "fichas", "api-%s.md" % sid(1)[:8])) as fh:
            self.assertEqual(fh.read(), "# api\n\nmy notes")
        self.assertTrue(os.path.isfile(os.path.join(d, "notes", "loose", "front-00000003.md")))
        self.assertTrue(os.path.islink(os.path.join(d, "notes", "sueltas")))
        self.assertTrue(os.path.isdir(os.path.join(config.TRASH, "vieja")))
        self.assertEqual(store.layout(), {"uno": {"x": 1, "y": 2}})
        # idempotent: once more changes nothing
        self.assertFalse(store.migrate_data(force=True))

    def test_upgrade_rewrites_settings_with_the_new_notes_path(self):
        self.old_data()
        store.forget()
        server.upgrade()
        with open(hives.settings_path("uno")) as fh:
            allow = json.load(fh)["permissions"]["allow"]
        self.assertIn("Edit(/%s/notes/**)" % hives.hive_dir("uno"), allow)
        with open(config.LAYOUT) as fh:
            self.assertEqual(json.load(fh), {"format": 2, "pos": {"uno": {"x": 1, "y": 2}}})

    def test_a_hook_migrates_too(self):
        self.old_data()
        store.forget()
        live_session(1, "api")
        out = run_hook("UserPromptSubmit", {"session_id": sid(1), "prompt": "put it in your notes"})
        self.assertIn("/notes/api-", out["hookSpecificOutput"]["additionalContext"])


class TestWiresWithoutGaps(Base):
    def hive(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        hives.create("one", PROJECT)
        for n in (1, 2, 3):
            hives.add("one", sid(n), name={3: "docs"}.get(n))
        hives.connect("one", sid(1), sid(3))
        return hives.load("one")

    def test_a_name_shared_by_several_doesnt_slip_through(self):
        self.hive()
        live_session(4, "docs")                   # another live “docs”, outside the hive
        c = hives.load("one")
        self.assertEqual(hives.recipients("docs", sessions.all(), c), [sid(3), sid(4)])
        self.assertIsNone(run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                                  "tool_input": {"to": "docs", "message": "x"}}))
        live_session(4, "front")                  # now it has the same name as an unwired one
        out = run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                      "tool_input": {"to": "front", "message": "x"}})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("2 sessions called “front”", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                                  "tool_input": {"to": "uds:/run/test/4.sock", "message": "x"}}))

    def test_a_closed_member_is_blocked_by_its_name_too(self):
        self.hive()
        hives.disconnect("one", sid(1), sid(3))
        hives.connect("one", sid(1), sid(2))
        out = run_hook("PreToolUse", {"session_id": sid(1), "tool_name": "SendMessage",
                                      "tool_input": {"to": "docs", "message": "x"}})
        self.assertIn("“docs”", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_hook_all_sets_the_block_too(self):
        os.makedirs(CLAUDE, exist_ok=True)
        with redirect_stdout(io.StringIO()):
            cli.main(["hook-all"])
        with open(os.path.join(CLAUDE, "settings.json")) as fh:
            h = json.load(fh)["hooks"]
        self.assertEqual(h["PreToolUse"][0]["matcher"], "SendMessage")
        with redirect_stdout(io.StringIO()):
            cli.main(["unhook-all"])
        with open(os.path.join(CLAUDE, "settings.json")) as fh:
            self.assertEqual(json.load(fh)["hooks"], {})


class TestNotes(Base):
    def test_talking_about_its_notes_reminds_it_which_file(self):
        live_session(1, "api")
        hives.create("one", PROJECT)
        run_hook("SessionStart", {"session_id": sid(1)}, "one")
        path = hives.notes_path(hives.load("one"), sid(1))
        for prompt in ("put that in your notes", "write it down in your md", "jot down that the demo is tomorrow",
                       "apúntalo en tu ficha", "ponlo en tu md", "Anota que mañana hay demo", "look at the board"):
            out = run_hook("UserPromptSubmit", {"session_id": sid(1), "prompt": prompt})
            self.assertIn(path, out["hookSpecificOutput"]["additionalContext"], prompt)
        self.assertIsNone(run_hook("UserPromptSubmit", {"session_id": sid(1), "prompt": "fix the payments test"}))

    def test_the_brief_says_the_notes_are_its_md(self):
        live_session(1, "api")
        hives.create("one", PROJECT)
        hives.add("one", sid(1))
        b = hives.brief(hives.load("one"), sid(1))
        self.assertIn("Your notes (your md)", b)
        self.assertIn(hives.notes_path(hives.load("one"), sid(1)), b)


class TestLaunch(Base):
    def setUp(self):
        super().setUp()
        fake_claude(sid(5))

    def args(self):
        with open(os.path.join(TMP, "args")) as fh:
            return fh.read().splitlines()

    def test_launch_puts_it_in_its_hive(self):
        hives.create("one", PROJECT)
        r = launch.launch("one", "tests", task="run the tests", model="sonnet", permissions="acceptEdits")
        self.assertEqual((r["job"], r["id"]), ("abcd1234", sid(5)))
        a = self.args()
        self.assertEqual(a[0], "--bg")
        self.assertEqual(a[a.index("--settings") + 1], hives.settings_path("one"))
        self.assertEqual(a[a.index("-n") + 1], "tests")
        self.assertEqual(a[a.index("--model") + 1], "sonnet")
        self.assertIn("run the tests", a[-1])
        self.assertEqual(hives.load("one")["sessions"][sid(5)]["name"], "tests")

    def test_launch_without_a_task_sends_no_message(self):
        hives.create("one", PROJECT)
        r = launch.launch("one", "quiet")
        self.assertEqual(r["id"], sid(5))
        a = self.args()
        self.assertEqual(a[-2:], ["-n", "quiet"])
        self.assertFalse(any("hive “one”" in x for x in a))
        self.assertIn(sid(5), hives.load("one")["sessions"])

    def test_just_opened_without_a_message_is_idle(self):
        s = {"alive": True, "kind": "job", "proc_status": "idle", "job_state": "working", "tempo": "blocked",
             "detail": "(idle — send a prompt to start)"}
        self.assertEqual(sessions.state(s), "idle")
        s["detail"] = "waiting for permission"
        self.assertEqual(sessions.state(s), "needs-you")

    def prepare_close(self):
        for f in ("calls", "rm-refuses"):
            try:
                os.remove(os.path.join(TMP, f))
            except FileNotFoundError:
                pass
        live_session(1, "api")
        hives.create("one", PROJECT)
        hives.add("one", sid(1))

    def test_close_stops_it_and_it_stays_in_the_hive(self):
        self.prepare_close()
        self.assertEqual(launch.close(sid(1))["done"], "stopped")
        self.assertEqual(calls(), ["stop %s" % sid(1)[:8]])
        self.assertIn(sid(1), hives.load("one")["sessions"])

    def test_close_and_delete_like_a_double_ctrl_x(self):
        self.prepare_close()
        self.assertEqual(launch.close(sid(1), delete=True)["done"], "deleted")
        self.assertEqual(calls(), ["stop %s" % sid(1)[:8], "rm %s" % sid(1)[:8]])
        self.assertNotIn(sid(1), hives.load("one")["sessions"])

    def test_if_claude_wont_delete_it_says_so_and_it_stays_in_the_hive(self):
        self.prepare_close()
        open(os.path.join(TMP, "rm-refuses"), "w").close()
        with self.assertRaises(ValueError) as cm:
            launch.close(sid(1), delete=True)
        self.assertIn("uncommitted", str(cm.exception))
        self.assertIn(sid(1), hives.load("one")["sessions"])

    def test_a_stopped_one_isnt_stopped_again(self):
        self.prepare_close()
        closed_job(3, "old", state="stopped")
        self.assertEqual(sessions.all()[sid(3)]["state"], "stopped")
        launch.close(sid(3), delete=True)
        self.assertEqual(calls(), ["rm %s" % sid(3)[:8]])

    def test_doesnt_close_a_terminal_one_or_an_unknown_one(self):
        self.prepare_close()
        live_session(2, "front", bg=False)
        with self.assertRaises(ValueError) as cm:
            launch.close(sid(2))
        self.assertIn("terminal normal", str(cm.exception))
        with self.assertRaises(ValueError):
            launch.close(sid(7))
        self.assertEqual(calls(), [])

    def test_doesnt_launch_two_with_the_same_name_in_a_hive(self):
        live_session(1, "api")
        hives.create("one", PROJECT)
        hives.add("one", sid(1))
        with self.assertRaises(ValueError) as cm:
            launch.launch("one", "API")
        self.assertIn("ya hay una sesión", str(cm.exception))
        self.assertEqual(calls(), [])

    def test_launch_validates(self):
        hives.create("one", PROJECT)
        for kw in ({"name": ""}, {"name": "x", "cwd": "/does/not/exist"}, {"name": "x", "model": "--rm -rf"},
                   {"name": "x", "permissions": "everything"}):
            with self.assertRaises(ValueError):
                launch.launch("one", **kw)
        with self.assertRaises(ValueError):
            launch.launch("nothing", "x")

    def test_settings_have_the_hooks(self):
        hives.create("one", PROJECT)
        with open(hives.settings_path("one")) as fh:
            h = json.load(fh)["hooks"]
        with open(hives.settings_path("one")) as fh:
            allow = json.load(fh)["permissions"]["allow"]
        self.assertIn("Edit(/%s/notes/**)" % hives.hive_dir("one"), allow)
        self.assertIn("SessionStart one", h["SessionStart"][0]["hooks"][0]["command"])
        self.assertEqual(h["PostToolUse"][0]["matcher"], "SendMessage")
        self.assertIn("UserPromptSubmit", h)


class TestCli(Base):
    def test_join_creates_the_hive_and_gives_the_role(self):
        live_session(1, "api")
        os.environ["CLAUDE_CODE_SESSION_ID"] = sid(1)
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli.main(["join", "New", "Hive"]), 0)
        finally:
            del os.environ["CLAUDE_CODE_SESSION_ID"]
        self.assertIn("hive “New Hive”", buf.getvalue())
        self.assertIn(sid(1), hives.load("new-hive")["sessions"])

    def test_join_outside_claude(self):
        os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["join", "x"]), 1)
        self.assertTrue(buf.getvalue().startswith("COULD NOT JOIN"))

    def test_install_replaces_the_old_colmena_command(self):
        commands = os.path.join(CLAUDE, "commands")
        os.makedirs(commands)
        with open(os.path.join(commands, "colmena.md"), "w") as fh:
            fh.write("!`%s unirse $ARGUMENTS`\n" % config.LIENZO_BIN)
        with open(os.path.join(commands, "other.md"), "w") as fh:
            fh.write("not ours")
        home = os.path.join(TMP, "home")
        old_home = config.HOME
        config.HOME = home                       # the desktop entries go to the fake home
        try:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["install"]), 0)
        finally:
            config.HOME = old_home
        self.assertEqual(sorted(os.listdir(commands)), ["hive.md", "other.md"])
        with open(os.path.join(commands, "hive.md")) as fh:
            self.assertIn("%s join $ARGUMENTS" % config.LIENZO_BIN, fh.read())


class TestServer(Base):
    @classmethod
    def setUpClass(cls):
        cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request(self, path, body=None, token=True, origin=True, host=None):
        h = {"Content-Type": "application/json"}
        if token:
            h["X-Lienzo"] = server.TOKEN
        if origin:
            h["Origin"] = "http://127.0.0.1:%d" % self.port
        if host:
            h["Host"] = host
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), headers=h,
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_token_survives_a_restart(self):
        t1 = server._token()
        path = os.path.join(config.DATA, "token")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(server._token(), t1)            # another start: the same token
        os.chmod(path, 0o644)                            # if someone else could read it, it changes
        self.assertNotEqual(server._token(), t1)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_events_send_the_state_and_then_the_changes(self):
        server.STATE.invalidate()
        sk = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sk.sendall(b"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        buf = b""
        while b'"hives"' not in buf:
            buf += sk.recv(65536)
        self.assertIn(b"text/event-stream", buf)
        self.assertIn(b"data: {", buf)
        hives.create("Fresh", PROJECT)
        server.STATE.get()                                 # what the watcher would do on seeing the change
        buf = b""
        while b"Fresh" not in buf:
            buf += sk.recv(65536)
        sk.close()

    def test_the_fingerprint_changes_when_something_changes(self):
        h = server.fingerprint()
        self.assertEqual(server.fingerprint(), h)
        hives.create("one", PROJECT)
        h2 = server.fingerprint()
        self.assertNotEqual(h2, h)
        live_session(1, "api")
        self.assertNotEqual(server.fingerprint(), h2)

    def test_page_with_token(self):
        code, body = self.request("/")
        self.assertEqual(code, 200)
        self.assertIn(server.TOKEN.encode(), body)

    def test_writes_need_token_origin_and_host(self):
        self.assertEqual(self.request("/api/hive", {"action": "create", "name": "x"}, token=False)[0], 403)
        self.assertEqual(self.request("/api/hive", {"action": "create", "name": "x"}, origin=False)[0], 403)
        self.assertEqual(self.request("/api/state", host="evil.example")[0], 403)
        self.assertIsNone(hives.load("x"))

    def test_create_and_see(self):
        code, body = self.request("/api/hive", {"action": "create", "name": "Web", "folder": PROJECT})
        self.assertEqual(code, 200, body)
        server.STATE.invalidate()
        code, body = self.request("/api/state")
        st = json.loads(body)
        self.assertEqual([c["name"] for c in st["hives"]], ["Web"])
        self.assertEqual((st["loose"], st["desktop"]), ([], DESKTOP))

    def test_errors_are_400(self):
        code, _body = self.request("/api/hive", {"action": "explode"})
        self.assertEqual(code, 400)
        code, _ = self.request("/api/notes", {"id": sid(1), "text": "x"})
        self.assertEqual(code, 400)

    def test_doesnt_serve_outside_web(self):
        for p in ("/web/../lienzo/config.py", "/web/%2e%2e/lienzo/config.py", "/web/nothing.js", "/web/vendor/LICENSE-xterm"):
            self.assertEqual(self.request(p)[0], 404, p)
        self.assertEqual(self.request("/web/js/main.js")[0], 200)

    def test_folder_picker(self):
        self.assertEqual(self.request("/api/folders", {}, token=False)[0], 403)
        code, body = self.request("/api/folders", {})
        self.assertEqual((code, json.loads(body)["path"]), (200, DESKTOP))
        code, body = self.request("/api/folders/new", {"parent": DESKTOP, "name": "x/../y"})
        self.assertEqual(code, 400)

    def test_terminal_needs_the_token(self):
        req = urllib.request.Request("http://127.0.0.1:%d/api/term?id=%s" % (self.port, sid(1)), headers={
            "Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": "x", "Sec-WebSocket-Version": "13",
            "Origin": "http://127.0.0.1:%d" % self.port, "Sec-WebSocket-Protocol": "lienzo, t.bad"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 403)


class TestFolders(Base):
    def setUp(self):
        super().setUp()
        shutil.rmtree(DESKTOP, ignore_errors=True)
        for d in ("my-app", "zeta/inside", ".hidden", "web/.git"):
            os.makedirs(os.path.join(DESKTOP, d))
        open(os.path.join(DESKTOP, "file.txt"), "w").close()

    def test_the_desktop_by_default(self):
        r = folders.listing()
        self.assertEqual(r["path"], DESKTOP)
        self.assertEqual(r["name"], "Escritorio")
        self.assertEqual([c["name"] for c in r["folders"]], ["my-app", "web", "zeta"])
        self.assertEqual([c["project"] for c in r["folders"]], [False, True, False])
        self.assertEqual(r["shortcuts"][0], {"name": "Escritorio", "path": DESKTOP})

    def test_inside_and_hidden(self):
        r = folders.listing(os.path.join(DESKTOP, "zeta", "inside"))
        self.assertEqual(r["name"], "Escritorio › zeta › inside")
        self.assertEqual(r["up"], os.path.join(DESKTOP, "zeta"))
        self.assertIn(".hidden", [c["name"] for c in folders.listing(DESKTOP, hidden=True)["folders"]])
        with self.assertRaises(ValueError):
            folders.listing(os.path.join(DESKTOP, "does-not-exist"))

    def test_new(self):
        r = folders.new(DESKTOP, "My project")
        self.assertTrue(os.path.isdir(os.path.join(DESKTOP, "My project")))
        self.assertEqual(r["name"], "Escritorio › My project")
        for bad in ("", "..", "a/b", ".hidden-one", "My project"):
            with self.assertRaises(ValueError, msg=bad):
                folders.new(DESKTOP, bad)

    def test_new_hive_on_the_desktop(self):
        self.assertEqual(hives.create("no folder")["folder"], DESKTOP)


class TestTrust(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(CLAUDE)
        self.json = os.path.join(CLAUDE, ".claude.json")
        with open(self.json, "w") as fh:
            json.dump({"numStartups": 7, "projects": {"/other": {"hasTrustDialogAccepted": True, "x": 1}}}, fh, indent=2)

    def test_records_folder_and_git_root_without_touching_the_rest(self):
        repo = os.path.join(TMP, "repo")
        shutil.rmtree(repo, ignore_errors=True)
        os.makedirs(os.path.join(repo, "sub"))
        subprocess.run(["git", "init", "-q", repo], check=True)
        changed = trust.trust(os.path.join(repo, "sub"))
        self.assertEqual(set(changed), {os.path.realpath(os.path.join(repo, "sub")), os.path.realpath(repo)})
        with open(self.json) as fh:
            d = json.load(fh)
        self.assertEqual(d["numStartups"], 7)
        self.assertEqual(d["projects"]["/other"], {"hasTrustDialogAccepted": True, "x": 1})
        self.assertTrue(d["projects"][os.path.realpath(repo)]["hasTrustDialogAccepted"])
        self.assertTrue(trust.is_trusted(os.path.join(repo, "sub")))
        self.assertEqual(trust.trust(os.path.join(repo, "sub")), [])

    def test_unreadable_file_is_left_alone(self):
        with open(self.json, "w") as fh:
            fh.write("{broken")
        with self.assertRaises(ValueError):
            trust.trust(PROJECT)
        with open(self.json) as fh:
            self.assertEqual(fh.read(), "{broken")


@unittest.skipUnless(shutil.which("node"), "md.js is only tested with node")
class TestMarkdown(unittest.TestCase):
    def render(self, md):
        code = ("global.window={};require(%r);process.stdout.write(window.MD.render(%s))"
                % (os.path.join(config.WEB, "md.js"), json.dumps(md)))
        return subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20, check=False).stdout

    def test_basics(self):
        html = self.render("# Hello\n\n- [x] done\n- [ ] missing\n  - sub\n\n**bold** and `code`")
        self.assertIn("<h1>Hello</h1>", html)
        self.assertIn('class="task done"', html)
        self.assertIn("<ul><li>sub</li></ul>", html)
        self.assertIn("<strong>bold</strong>", html)
        self.assertIn("<code>code</code>", html)

    def test_escapes_html_and_odd_links(self):
        html = self.render("<script>alert(1)</script> [x](javascript:alert(1)) [ok](https://a.b)")
        self.assertNotIn("<script>", html)
        self.assertNotIn("javascript:", html)
        self.assertIn('href="https://a.b"', html)

    def test_table_and_code(self):
        html = self.render("| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nx = '<b>'\n```")
        self.assertIn("<th>a</th>", html)
        self.assertIn("&lt;b&gt;", html)




class TestLayout(unittest.TestCase):
    def setUp(self):
        reset()

    def test_hive_size_is_kept_when_the_hive_moves(self):
        store.save_layout({"one": {"x": 10, "y": 20, "w": 900, "h": 640}, "c:" + sid(1): {"x": 16, "y": 16}})
        store.save_layout({"one": {"x": 50, "y": 60}})
        self.assertEqual(store.layout()["one"], {"x": 50.0, "y": 60.0, "w": 900.0, "h": 640.0})
        self.assertEqual(store.layout()["c:" + sid(1)], {"x": 16.0, "y": 16.0})
        store.save_layout({"one": {"x": 50, "y": 60, "w": -5, "h": "big"}})
        self.assertEqual(store.layout()["one"], {"x": 50.0, "y": 60.0, "w": 0.0, "h": 640.0})

class TestOpenWindow(unittest.TestCase):
    """`lienzo open`: the board in an app window of a Chromium-based browser, or a tab."""

    def opened(self, found, tab=False):
        from unittest import mock
        with mock.patch("shutil.which", lambda b: "/usr/bin/" + b if b in found else None), \
             mock.patch("subprocess.Popen") as popen:
            cli.open_window("http://127.0.0.1:7790/", tab=tab)
        return popen.call_args[0][0]

    def test_app_window_with_a_chromium_browser(self):
        self.assertEqual(self.opened({"chromium", "firefox"}),
                         ["/usr/bin/chromium", "--app=http://127.0.0.1:7790/", "--class=lienzo-v2"])

    def test_default_browser_otherwise_or_with_tab(self):
        self.assertEqual(self.opened({"firefox"}), ["xdg-open", "http://127.0.0.1:7790/"])
        self.assertEqual(self.opened({"google-chrome"}, tab=True), ["xdg-open", "http://127.0.0.1:7790/"])


if __name__ == "__main__":
    unittest.main()
