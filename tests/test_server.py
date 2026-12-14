"""The HTTP API end to end (real server on a free port, isolated state) + front-end/API consistency."""
import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from helpers import ROOT, IsolatedTestCase, add_recipe

import app
from receptyapp import db


class Server(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        for i in range(6):
            add_recipe(self.conn, f"Jídlo {i}")
        add_recipe(self.conn, "Polévka", category="Polévky")
        add_recipe(self.conn, "Nápad", source="idea")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def call(self, path, body=None):
        req = urllib.request.Request(self.base + path, headers={"Content-Type": "application/json"},
                                     data=None if body is None else json.dumps(body).encode())
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
            return json.loads(data) if "json" in r.headers["Content-Type"] else data.decode()

    def status(self, path, body=None):
        try:
            self.call(path, body)
            return 200
        except urllib.error.HTTPError as err:
            return err.code

    def test_pages_are_served(self):
        self.assertIn("ReceptyApp", self.call("/"))
        self.assertIn("switchTab", self.call("/static/app.js"))
        self.assertIn(":root", self.call("/static/style.css"))

    def test_full_flow(self):
        st = self.call("/api/state")
        self.assertEqual(st["counts"]["never_sent"], 8)
        self.assertIsNone(self.call("/api/plan"))
        p = self.call("/api/plan/generate", {})
        self.assertEqual([s["label"] for s in p["slots"]], ["Hlavní jídlo 1", "Hlavní jídlo 2", "Polévka"])
        rid = p["slots"][0]["options"][1]
        p = self.call(f"/api/plan/{p['id']}/choose", {"slot": 0, "recipe_id": rid})
        self.assertEqual(p["slots"][0]["chosen"], rid)
        self.assertEqual(self.call(f"/api/recipes/{rid}/vote", {"value": 1})["net"], 1)
        self.assertEqual(self.call(f"/api/recipes/{rid}/vote", {"value": 0})["net"], 0)  # undo
        res = self.call(f"/api/plan/{p['id']}/send", {})
        self.assertIn("Nákupní seznam", self.call(res["url"]))
        self.assertEqual(self.status(f"/api/plan/{p['id']}/send", {}), 400)
        hist = self.call("/api/history")
        self.assertEqual(hist[0]["slots"][0]["chosen"]["id"], rid)
        self.assertIn("Záznam rozhodnutí", self.call("/api/decisions")["markdown"])
        self.assertTrue((self.tmp / "decisions.md").exists())

    def test_settings_roundtrip_and_ignore_unknown_keys(self):
        s = self.call("/api/settings", {"options_per_slot": 2, "hacker": 1})
        self.assertEqual(s["options_per_slot"], 2)
        self.assertNotIn("hacker", s)

    def test_recipe_update(self):
        rid = db.all_recipes(self.conn)[0]["id"]
        r = self.call(f"/api/recipes/{rid}", {"active": False, "difficulty_override": "complex"})
        self.assertEqual((r["active"], r["difficulty_effective"]), (0, "complex"))
        self.assertEqual(self.status(f"/api/recipes/{rid}", {"difficulty_override": "nonsense"}), 400)

    def test_errors(self):
        self.assertEqual(self.status("/static/../app.py"), 404)
        self.assertEqual(self.status("/outbox/../data/receptyapp.db"), 404)
        self.assertEqual(self.status("/api/nope"), 404)
        self.assertEqual(self.status("/api/plan/999/reroll", {"slot": 0}), 400)
        p = self.call("/api/plan/generate", {})
        self.assertEqual(self.status(f"/api/plan/{p['id']}/reroll", {"slot": 99}), 400)


class FrontendMatchesApi(unittest.TestCase):
    def test_every_api_call_in_app_js_has_a_route(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        paths = set(re.findall(r"api\(`?'?(/api/[^'`,)]*)", js))
        self.assertGreater(len(paths), 8)
        for p in paths:
            concrete = re.sub(r"\$\{[^}]+\}", "1", p)
            with self.subTest(p):
                self.assertTrue(any(re.fullmatch(rx, concrete) for _, rx, _ in app.ROUTES), p)

    def test_brackets_nest_correctly_in_app_js(self):
        """Cheap syntax sanity check (no Node.js here) – see tests/jscheck.py."""
        import jscheck
        self.assertEqual(jscheck.check((ROOT / "static" / "app.js").read_text(encoding="utf-8")), [])

    def test_jscheck_catches_mistakes(self):
        import jscheck
        self.assertEqual(jscheck.check("const a = `x ${f(1)} y`; if (a) { b(/[)]/g, ')'); }"), [])
        self.assertTrue(jscheck.check("function f() { g(1; }"))
        self.assertTrue(jscheck.check("const s = `a ${b(}`;"))


if __name__ == "__main__":
    unittest.main()
