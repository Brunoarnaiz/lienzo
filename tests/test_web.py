"""Tests for the page in a real browser (headless Chromium, through Playwright).

They start the Lienzo server with the fake data and fake `claude` from helpers.py and do what a
person would: drag things around, wire sessions, zoom, close sessions, edit notes. Without
Playwright (pip install playwright && playwright install chromium) they are skipped.

  python3 -m unittest discover -s tests -p test_web.py -v
"""
import threading
import time
import unittest

from helpers import PROJECT, calls, fake_claude, live_session, reset, sid
from lienzo import hives, server, store

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:                                  # pragma: no cover
    sync_playwright = None


def _browser():
    if sync_playwright is None:
        return None, None, "no Playwright"
    try:
        pw = sync_playwright().start()
        return pw, pw.chromium.launch(), None
    except Exception as exc:                         # noqa: BLE001 — Chromium not installed, etc.
        return None, None, "no Chromium: %s" % str(exc).splitlines()[0]


class TestWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw, cls.browser, why = _browser()
        if why:
            raise unittest.SkipTest(why)
        cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.srv.daemon_threads = True
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        server.start_watcher()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        reset()
        fake_claude(sid(9))
        server.STATE.invalidate()
        self.page = self.browser.new_page(viewport={"width": 1500, "height": 950})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        # nothing from outside (Google Fonts): only Lienzo itself
        self.page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(self.base) else r.abort())

    def tearDown(self):
        self.page.close()
        self.assertEqual(self.errors, [], "JavaScript errors on the page")

    # ── setup ──────────────────────────────────────────────────────────────
    def hive(self, slug, *ns, names=None):
        hives.create(slug, PROJECT)
        for n in ns:
            hives.add(slug, sid(n), name=(names or {}).get(n))
        server.STATE.invalidate()

    def open(self):
        self.page.goto(self.base + "/")
        expect(self.page.locator("#summary")).not_to_contain_text("conectando")

    def card(self, n):
        return self.page.locator('.card[data-sid="%s"]' % sid(n))

    def center(self, loc):
        b = loc.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def mouse_drag(self, src, dst):
        """With the real mouse (pointerdown → pointermove → pointerup), like drawing a wire."""
        m = self.page.mouse
        m.move(*self.center(src))
        m.down()
        x, y = self.center(dst)
        m.move(x, y, steps=12)
        m.up()

    def wait_for(self, fn, msg="didn't happen", t=6.0):
        end = time.time() + t
        while time.time() < end:
            if fn():
                return
            # no time.sleep: the page's requests go through page.route, which is only served
            # while Playwright is being called
            self.page.wait_for_timeout(100)
        self.fail(msg)

    def layout(self):
        return store.layout()

    # ── what you see ───────────────────────────────────────────────────────
    def test_paints_hives_cards_and_loose_sessions(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        live_session(3, "free")
        self.hive("one", 1, 2)
        self.open()
        expect(self.page.locator('.hive[data-slug="one"] .card')).to_have_count(2)
        expect(self.card(1).locator(".card-md h1")).to_have_text("api")
        expect(self.page.locator(".hive .path")).to_contain_text("sin conexiones: todas hablan con todas")
        expect(self.page.locator("#loose-list li")).to_contain_text(["free"])
        expect(self.page.locator("#summary")).to_contain_text("1 colmena · 2 sesiones")

    def test_seven_sessions_in_one_hive(self):
        for n in range(1, 8):
            live_session(n, "s%d" % n, status="busy" if n % 2 else "idle")
        self.hive("big", *range(1, 8))
        for n in range(2, 8):
            hives.connect("big", sid(1), sid(n))
        self.open()
        expect(self.page.locator(".hive .card")).to_have_count(7)
        expect(self.page.locator("#lines .wire-g")).to_have_count(6)
        # cards don't overlap
        boxes = [self.card(n).bounding_box() for n in range(1, 8)]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                overlap = (a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"]
                           and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"])
                self.assertFalse(overlap, (a, b))

    # ── wires ──────────────────────────────────────────────────────────────
    def test_wire_is_drawn_and_removed(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        self.hive("one", 1, 2)
        self.open()
        self.mouse_drag(self.card(1).locator(".plug"), self.card(2))
        self.wait_for(lambda: hives.wires(hives.load("one")) == [sorted([sid(1), sid(2)])], "no wire")
        expect(self.page.locator("#lines .wire-g")).to_have_count(1)
        expect(self.page.locator(".hive .path")).to_contain_text("1 conexión")
        expect(self.page.locator("#detail")).to_be_hidden()          # dropping the wire doesn't open the session
        self.page.locator("#lines .wire-g .wire-hit").dispatch_event("click")
        self.wait_for(lambda: hives.wires(hives.load("one")) == [], "the wire is still there")
        expect(self.page.locator("#lines .wire-g")).to_have_count(0)

    def test_no_wires_across_hives(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        live_session(3, "other")
        self.hive("one", 1, 2)
        self.hive("two", 3)
        self.open()
        self.mouse_drag(self.card(1).locator(".plug"), self.card(3))
        expect(self.page.locator("#toast")).to_contain_text("misma colmena")
        self.assertEqual(hives.wires(hives.load("one")), [])

    # ── loose sessions on the board ────────────────────────────────────────
    def test_new_hive_with_enter_creates_it_and_cancel_does_not(self):
        """Intro en el nombre crea la colmena: antes el botón por defecto del formulario era Cancelar
        (el primero de envío en el DOM) y el diálogo se cerraba sin crear nada."""
        self.open()
        self.page.click("#btn-hive")
        self.page.fill("#dlg-hive input[name=name]", "con intro")
        self.page.press("#dlg-hive input[name=name]", "Enter")
        expect(self.page.locator("#dlg-hive")).not_to_have_attribute("open", "")
        expect(self.page.locator("#hive-list")).to_contain_text("con intro")
        self.assertEqual([c["slug"] for c in hives.list_hives()], ["con-intro"])
        self.page.click("#btn-hive")
        self.page.fill("#dlg-hive input[name=name]", "cancelada")
        self.page.click("#dlg-hive .dlg-cancel")
        expect(self.page.locator("#dlg-hive")).not_to_have_attribute("open", "")
        self.assertEqual([c["slug"] for c in hives.list_hives()], ["con-intro"])

    def test_loose_session_to_the_board_and_then_into_a_hive(self):
        live_session(1, "api")
        live_session(3, "free")
        self.hive("one", 1)
        self.open()
        li = self.page.locator("#loose-list li", has_text="free")
        li.drag_to(self.page.locator("#board"), target_position={"x": 1100, "y": 700})
        self.wait_for(lambda: "s:" + sid(3) in self.layout(), "not recorded on the board")
        expect(self.page.locator(".card.on-board")).to_have_count(1)
        self.card(3).drag_to(self.page.locator('.hive[data-slug="one"]'))
        self.wait_for(lambda: sid(3) in hives.load("one")["sessions"], "didn't join the hive")
        self.wait_for(lambda: "s:" + sid(3) not in self.layout(), "still recorded on the board")
        expect(self.page.locator('.hive[data-slug="one"] .card')).to_have_count(2)

    # ── moving cards and resizing hives ────────────────────────────────────
    def drag_by(self, loc, dx, dy):
        m = self.page.mouse
        x, y = self.center(loc)
        m.move(x, y)
        m.down()
        m.move(x + dx, y + dy, steps=15)
        m.up()

    def test_a_card_stays_where_you_drop_it_inside_its_hive(self):
        live_session(1, "api")
        live_session(2, "front")
        self.hive("one", 1, 2)
        self.open()
        self.wait_for(lambda: "c:" + sid(2) in self.layout(), "new cards don't get a spot")
        body = self.page.locator('.hive[data-slug="one"] .hive-body')
        w0 = body.bounding_box()["width"]
        before = self.layout()["c:" + sid(2)]
        self.drag_by(self.card(2).locator(".card-head"), 150, 180)
        self.wait_for(lambda: self.layout()["c:" + sid(2)]["x"] > before["x"] + 120, "the new spot isn't saved")
        self.assertEqual(set(hives.load("one")["sessions"]), {sid(1), sid(2)})
        expect(self.page.locator('.hive[data-slug="one"] .hive-body > .card')).to_have_count(2)
        self.assertGreater(body.bounding_box()["width"], w0 + 100)         # the hive grew to hold it
        expect(self.page.locator("#detail")).to_be_hidden()                # a drag isn't a click
        # after a reload it is still there
        self.page.reload()
        box = self.card(2).bounding_box()
        self.assertAlmostEqual(box["x"] - body.bounding_box()["x"], self.layout()["c:" + sid(2)]["x"], delta=3)

    def test_hive_resizes_from_its_corner_but_not_smaller_than_its_cards(self):
        live_session(1, "api")
        self.hive("one", 1)
        self.open()
        body = self.page.locator('.hive[data-slug="one"] .hive-body')
        grip = self.page.locator('.hive[data-slug="one"] .hive-grip')
        b0 = body.bounding_box()
        self.drag_by(grip, 300, 200)
        self.wait_for(lambda: self.layout().get("one", {}).get("w"), "the size isn't saved")
        b1 = body.bounding_box()
        self.assertAlmostEqual(b1["width"], b0["width"] + 300, delta=4)
        self.assertAlmostEqual(b1["height"], b0["height"] + 200, delta=4)
        # moving the hive keeps its size
        self.drag_by(self.page.locator('.hive[data-slug="one"] .hive-title'), 60, 40)
        self.wait_for(lambda: self.layout()["one"]["x"] != 0 and self.layout()["one"].get("w"), "size lost")
        # can't make it smaller than the card it holds
        self.drag_by(grip, -2000, -2000)
        self.page.wait_for_timeout(300)
        b2, card = body.bounding_box(), self.card(1).bounding_box()
        self.assertGreaterEqual(b2["x"] + b2["width"], card["x"] + card["width"])
        self.assertGreaterEqual(b2["y"] + b2["height"], card["y"] + card["height"])

    def test_a_card_leaves_its_hive_only_with_a_clear_drop_away(self):
        live_session(1, "api")
        live_session(2, "front")
        self.hive("one", 1, 2)
        self.open()
        hive = self.page.locator('.hive[data-slug="one"]')
        # just past the right edge: it stays in (and the hive grows)
        h, c = hive.bounding_box(), self.card(2).bounding_box()
        self.drag_by(self.card(2).locator(".card-head"), h["x"] + h["width"] + 20 - (c["x"] + c["width"] / 2), 0)
        self.page.wait_for_timeout(400)
        self.assertIn(sid(2), hives.load("one")["sessions"])
        # far away: loose on the board
        self.drag_by(self.card(2).locator(".card-head"), 0, hive.bounding_box()["height"] + 300)
        self.wait_for(lambda: sid(2) not in hives.load("one")["sessions"], "didn't leave the hive")
        self.wait_for(lambda: "s:" + sid(2) in self.layout(), "not placed on the board")
        expect(self.page.locator(".card.on-board")).to_have_count(1)

    # ── zoom ───────────────────────────────────────────────────────────────
    def test_zoom_stays_sharp(self):
        live_session(1, "api")
        self.hive("one", 1)
        self.open()
        world = self.page.locator("#world")
        self.page.mouse.move(700, 400)
        self.page.keyboard.down("Control")
        self.page.mouse.wheel(0, -300)
        self.page.keyboard.up("Control")
        expect(world).to_have_class("moving")                       # while moving: one layer
        expect(world).not_to_have_class("moving", timeout=2000)      # still: repainted sharp
        tr = world.evaluate("e => e.style.transform")
        x, y = [float(v) for v in tr.split("translate(")[1].split(")")[0].replace("px", "").split(",")]
        self.assertEqual((x, y), (round(x), round(y)), tr)
        self.assertIn("scale(", tr)

    # ── closing a session ──────────────────────────────────────────────────
    def test_close_then_delete_with_two_clicks(self):
        live_session(1, "api")
        live_session(2, "front", bg=False)
        self.hive("one", 1, 2)
        self.open()
        expect(self.card(2).locator(".card-close")).to_have_count(0)     # a terminal session can't be closed
        self.card(1).locator(".card-close").click(force=True)
        self.wait_for(lambda: "stop " + sid(1)[:8] in calls(), "not stopped")
        expect(self.card(1).locator(".card-close")).to_have_class("card-close armed")
        self.card(1).locator(".card-close").click(force=True)
        self.wait_for(lambda: "rm " + sid(1)[:8] in calls(), "not deleted")
        self.wait_for(lambda: sid(1) not in hives.load("one")["sessions"], "still in the hive")

    # ── the session view ───────────────────────────────────────────────────
    def test_session_view_opens_edits_and_closes(self):
        live_session(1, "api")
        self.hive("one", 1)
        self.open()
        self.card(1).locator(".card-md").click()
        expect(self.page.locator("#detail")).to_be_visible()
        self.assertTrue(self.page.url.endswith("/s/" + sid(1)))
        self.page.locator("#edit-notes").click()
        self.page.locator("#notes-text").fill("# api\n\n## Status\ntrying Lienzo out")
        self.page.locator("#save-notes").click()
        expect(self.page.locator("#detail-md h2")).to_have_text(["Status"])
        c = hives.load("one")
        self.assertIn("trying Lienzo out", hives.read_notes(c, sid(1)))
        self.page.locator("#detail-md").click()
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#detail")).to_be_hidden()
        expect(self.card(1).locator(".card-md")).to_contain_text("trying Lienzo out")

    def test_terminal_draws_with_webgl_or_falls_back_to_the_dom(self):
        """Con WebGL, xterm dibuja él mismo los caracteres de bloque y caja (el logo de Claude Code);
        sin WebGL se queda con el renderizador DOM. En los dos casos la terminal se pinta y sin errores."""
        live_session(1, "api")
        self.hive("one", 1)
        self.open()
        self.card(1).locator(".card-md").click()
        expect(self.page.locator("#term .xterm")).to_be_visible()
        if self.page.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
            expect(self.page.locator("#term .xterm-screen canvas")).not_to_have_count(0)
            expect(self.page.locator("#term .xterm-rows")).to_have_count(0)
        else:
            expect(self.page.locator("#term .xterm-rows")).to_have_count(1)
        self.page.locator("#close-detail").click()      # Escape, con el foco en la terminal, es para Claude
        expect(self.page.locator("#detail")).to_be_hidden()
        expect(self.page.locator("#term .xterm")).to_have_count(0)

    def test_changes_arrive_without_polling(self):
        """The server pushes (/api/events): the page doesn't ask every 2 s."""
        live_session(1, "api")
        self.hive("one", 1)
        asked = []
        self.page.on("request", lambda r: asked.append(r.url) if "/api/state" in r.url else None)
        self.open()
        self.page.wait_for_timeout(3000)
        self.assertEqual(len(asked), 1, asked)       # only the first one; then events
        hives.write_notes(sid(1), "# api\n\nwritten by the session")
        expect(self.card(1).locator(".card-md")).to_contain_text("written by the session", timeout=3000)
        live_session(2, "new", bg=False)
        expect(self.page.locator("#loose-list li")).to_contain_text(["new"], timeout=3000)
        self.assertEqual(len(asked), 1, asked)


if __name__ == "__main__":
    unittest.main()
