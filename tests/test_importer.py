"""Parsing of the recepty/*.docx files and import rules."""
import tempfile
import unittest
from pathlib import Path

from helpers import IsolatedTestCase, make_docx

from receptyapp import db, importer
from receptyapp.importer import classify_path, complexity_of, difficulty_of, docx_lines, guess_category, parse_lines


class ParseLines(unittest.TestCase):
    def test_structured_recipe(self):
        r = parse_lines(["Kuře na paprice", "Hlavní jídla", "4 porce", "", "INGREDIENCE:", "2 papriky",
                         "600g kuřecích řízků", "", "POSTUP:", "Upéct papriky.", "Smíchat.",
                         " *Inspirace: Kuchařka pro dceru"], "fallback")
        self.assertEqual(r["title"], "Kuře na paprice")
        self.assertEqual(r["doc_category"], "Hlavní jídla")
        self.assertEqual(r["portions"], "4 porce")
        self.assertEqual(r["ingredients"], ["2 papriky", "600g kuřecích řízků"])
        self.assertEqual(r["steps"], ["Upéct papriky.", "Smíchat."])
        self.assertIn("Inspirace", r["notes"])
        self.assertTrue(r["structured"])

    def test_text_after_marker_on_same_line(self):
        r = parse_lines(["Test", "INGREDIENCE: 1 vejce", "POSTUP: Uvařit."], "x")
        self.assertEqual(r["ingredients"], ["1 vejce"])
        self.assertEqual(r["steps"], ["Uvařit."])

    def test_unstructured_recipe_keeps_text_as_steps(self):
        r = parse_lines(["DOMÁCÍ PIZZA", "Těsto: mouka, voda", "Nahoru: sýr"], "x")
        self.assertEqual(r["title"], "Domácí pizza")  # ALL CAPS gets tidied
        self.assertFalse(r["structured"])
        self.assertEqual(len(r["steps"]), 2)

    def test_title_falls_back_to_file_name_when_first_line_is_an_ingredient(self):
        r = parse_lines(["650g hovězí", "1 mrkev"], "svíčková")
        self.assertEqual(r["title"], "Svíčková")

    def test_empty_document(self):
        self.assertIsNone(parse_lines(["", "  "], "x"))


class Docx(unittest.TestCase):
    def test_reads_paragraphs_and_line_breaks(self):
        with tempfile.TemporaryDirectory() as d:
            p = make_docx(Path(d) / "a.docx", ["Titulek", "INGREDIENCE:", "1 vejce\n2 rajčata", "POSTUP:", "A &amp; B"])
            lines = docx_lines(p)
        self.assertEqual(lines, ["Titulek", "INGREDIENCE:", "1 vejce", "2 rajčata", "POSTUP:", "A &amp; B"])


class Classification(unittest.TestCase):
    def test_folders(self):
        P = Path
        self.assertEqual(classify_path(P("Hlavní jídla/S masem/x.docx")), ("Hlavní jídla", "S masem", "ok"))
        self.assertEqual(classify_path(P("Polévky/Krémy/x.docx")), ("Polévky", "Krémy", "ok"))
        self.assertIsNone(classify_path(P("MEAL PREP.docx")))  # loose root notes
        self.assertIsNone(classify_path(P("000 BLW/x.docx")))
        self.assertEqual(classify_path(P("000_Recepty na vyzkoušení/Slaná jídla/x.docx")),
                         ("Hlavní jídla", "Slaná jídla", "untested"))
        self.assertEqual(classify_path(P("000_Buď zlepšit, nebo smazat/x.docx"))[2], "soso")

    def test_guess_category(self):
        self.assertEqual(guess_category("Cheesecake s malinami"), "Dezerty")
        self.assertEqual(guess_category("Kedlubnový krém"), "Polévky")
        self.assertEqual(guess_category("svíčková"), "Hlavní jídla")
        self.assertEqual(guess_category("Smoothies"), "Ostatní")


class Difficulty(unittest.TestCase):
    def test_short_is_easy_long_and_slow_is_complex(self):
        easy = complexity_of(["1 vejce", "sůl"], ["Uvařit vejce."], True)
        slow = complexity_of(["a"] * 12, ["Namočit přes noc.", "Nechat kynout 2 hodiny."] * 5, True)
        self.assertEqual(difficulty_of(easy), "easy")
        self.assertEqual(difficulty_of(slow), "complex")
        self.assertLess(easy, slow)

    def test_thresholds(self):
        self.assertEqual(difficulty_of(17), "easy")
        self.assertEqual(difficulty_of(17.1), "medium")
        self.assertEqual(difficulty_of(26.1), "complex")


class Rescan(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self._dir = importer.RECEPTY_DIR
        importer.RECEPTY_DIR = self.tmp / "recepty"
        make_docx(importer.RECEPTY_DIR / "Hlavní jídla" / "A.docx", ["Jídlo A", "INGREDIENCE:", "1 vejce", "POSTUP:", "Uvařit."])
        make_docx(importer.RECEPTY_DIR / "Polévky" / "B.docx", ["Polévka B", "INGREDIENCE:", "1 l vody", "POSTUP:", "Vařit."])
        make_docx(importer.RECEPTY_DIR / "MEAL PREP.docx", ["poznámky"])

    def tearDown(self):
        importer.RECEPTY_DIR = self._dir
        super().tearDown()

    def mine(self):
        return {r["title"]: r for r in db.all_recipes(self.conn) if r["source"] == "mine"}

    def test_import_keeps_votes_and_marks_missing(self):
        res = importer.rescan(self.conn)
        self.assertGreaterEqual(res["added"], 2)
        self.assertEqual(set(self.mine()), {"Jídlo A", "Polévka B"})
        rid = self.mine()["Jídlo A"]["id"]
        self.conn.execute("INSERT INTO votes(recipe_id, value, created) VALUES(?, 1, 'x')", (rid,))
        self.conn.commit()
        (importer.RECEPTY_DIR / "Polévky" / "B.docx").unlink()
        importer.rescan(self.conn)
        mine = self.mine()
        self.assertEqual(mine["Jídlo A"]["id"], rid)   # same row …
        self.assertEqual(mine["Jídlo A"]["net"], 1)     # … votes kept
        self.assertEqual(mine["Polévka B"]["missing"], 1)

    def test_bundled_json_recipes_are_imported(self):
        importer.rescan(self.conn)
        sources = {r["source"] for r in db.all_recipes(self.conn)}
        self.assertTrue({"mine", "added", "idea"} <= sources)


if __name__ == "__main__":
    unittest.main()
