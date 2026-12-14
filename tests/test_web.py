"""The light single-file version (build_web.py → index.html).

The page's JavaScript really runs here, in Node.js or the Node inside VS Code – no browser.
Without either of them those tests are skipped.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

import build_web
from receptyapp import importer, shopping


def find_node():
    """-> (executable, extra environment) or None"""
    if shutil.which("node"):
        return shutil.which("node"), {}
    for base in (os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("ProgramFiles", "")):
        exe = Path(base) / "Microsoft VS Code" / "Code.exe"
        if exe.is_file():
            return str(exe), {"ELECTRON_RUN_AS_NODE": "1"}
    return None


NODE = find_node()


@unittest.skipUnless(importer.RECEPTY_DIR.exists(), "recepty/ folder not present")
class LightVersion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = build_web.collect()
        cls.page = build_web.render(cls.recipes)

    def test_one_small_file_that_loads_nothing_else(self):
        self.assertLess(len(self.page.encode("utf-8")), 500_000)
        self.assertNotIn("/static/", self.page)
        self.assertIsNone(re.search(r"<(script|link|img|iframe)[^>]*\b(src|href)=", self.page))
        self.assertIn('content="noindex"', self.page)

    def test_recipes_and_ids(self):
        ids = [r["id"] for r in self.recipes]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(0 < i < 2 ** 53 for i in ids), "exact in JavaScript")
        self.assertEqual(ids, [r["id"] for r in build_web.collect()], "ids survive a rebuild")
        self.assertEqual({r["category"] for r in self.recipes}, {"Hlavní jídla", "Polévky", "Saláty"})

    def test_recipe_text_cannot_break_out_of_the_script(self):
        evil = {**self.recipes[0], "title": "</script><script>alert(1)</script>"}
        self.assertEqual(build_web.render([evil]).count("</script>"), 3)

    @unittest.skipUnless(NODE, "needs Node.js or VS Code")
    def test_page_code_runs_and_matches_python(self):
        exe, env = NODE
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "index.html"
            page.write_text(self.page, encoding="utf-8")
            res = subprocess.run([exe, str(ROOT / "tests" / "web_harness.js"), str(page)],
                                 env={**os.environ, **env}, capture_output=True, encoding="utf-8", timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        rs = self.recipes
        groups = [[r] for r in rs] + [rs[i:i + 4] for i in range(0, len(rs), 4)] + [rs]
        for group, js in zip(groups, json.loads(res.stdout)["lists"], strict=True):
            with self.subTest([r["title"] for r in group][:4]):
                self.assertEqual(js, shopping.build(group))


if __name__ == "__main__":
    unittest.main()
