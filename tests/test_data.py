"""The bundled recipe files and the real recepty/ folder (skipped if the folder is absent)."""
import json
import unittest

import helpers  # noqa: F401

from receptyapp import importer
from receptyapp.db import DEFAULT_SETTINGS

LUNCH = set(DEFAULT_SETTINGS["meal_categories"])


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


class BundledFiles(unittest.TestCase):
    def check_file(self, path):
        recipes = load(path)
        self.assertTrue(recipes)
        titles = [r["title"] for r in recipes]
        self.assertEqual(len(titles), len(set(titles)), f"duplicate titles in {path.name}")
        for r in recipes:
            with self.subTest(r["title"]):
                self.assertIn(r["category"], LUNCH)
                self.assertTrue(r["ingredients"] and r["steps"])
                self.assertTrue(all(isinstance(x, str) and x.strip() for x in r["ingredients"] + r["steps"]))
                self.assertIsInstance(r.get("minutes", 0), int)
        return recipes

    def test_easy_recipes(self):
        self.check_file(importer.EASY_FILE)

    def test_ideas_explain_why_they_fit(self):
        for r in self.check_file(importer.IDEAS_FILE):
            self.assertTrue(r.get("notes", "").startswith("Proč:"), r["title"])

    def test_no_title_in_both_files(self):
        easy = {r["title"].lower() for r in load(importer.EASY_FILE)}
        ideas = {r["title"].lower() for r in load(importer.IDEAS_FILE)}
        self.assertFalse(easy & ideas)


@unittest.skipUnless(importer.RECEPTY_DIR.exists(), "recepty/ folder not present")
class RealFolder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recipes = list(importer.scan_folder())
        cls.skipped = importer.scan_folder.skipped

    def test_everything_parses(self):
        self.assertEqual(self.skipped, [])
        self.assertGreater(len(self.recipes), 300)

    def test_enough_lunch_recipes_of_each_difficulty(self):
        lunch = [r for r in self.recipes if r["category"] in LUNCH]
        self.assertGreater(len(lunch), 100)
        for d in ("easy", "medium", "complex"):
            self.assertGreater(sum(r["difficulty"] == d for r in lunch), 10, d)

    def test_known_recipe(self):
        r = next(r for r in self.recipes if r["key"] == "Hlavní jídla/S masem/Kuře na paprice.docx")
        self.assertEqual(r["title"], "Kuře na paprice")
        self.assertEqual(r["portions"], "4 porce")
        self.assertEqual(len(r["ingredients"]), 6)
        self.assertEqual(r["category"], "Hlavní jídla")
        self.assertEqual(r["subcategory"], "S masem")

    def test_skipped_folders_and_collections(self):
        keys = [r["key"] for r in self.recipes]
        self.assertFalse(any(k.startswith("000 BLW/") for k in keys))
        self.assertFalse(any("/" not in k for k in keys), "loose root files are notes, not recipes")
        self.assertFalse(any(k.endswith("KUCHAŘKA PRO DCERU.docx") for k in keys))

    def test_ideas_are_not_already_in_the_collection(self):
        mine = {r["title"].lower() for r in self.recipes}
        for r in load(importer.IDEAS_FILE):
            self.assertNotIn(r["title"].lower(), mine)


if __name__ == "__main__":
    unittest.main()
