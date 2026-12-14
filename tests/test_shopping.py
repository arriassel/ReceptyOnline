"""Shopping list: parsing amounts, merging, sections, pantry left out."""
import unittest

import helpers  # noqa: F401  (sets sys.path)

from receptyapp.shopping import build, fmt_amount, parse_line, section_of


class ParseLine(unittest.TestCase):
    def check(self, line, low, high, unit, name):
        p = parse_line(line)
        self.assertEqual((p["low"], p["high"], p["unit"], p["name"]), (low, high, unit, name), line)

    def test_amounts_and_units(self):
        self.check("600g kuřecích řízků", 600, None, "g", "kuřecích řízků")
        self.check("1 kg brambor", 1000, None, "g", "brambor")
        self.check("2 dl smetany", 200, None, "ml", "smetany")
        self.check("1,5 l vody", 1500, None, "ml", "vody")
        self.check("2 velké červené papriky", 2, None, "", "velké červené papriky")
        self.check("12-15 stroužků česneku", 12, 15, "stroužek", "česneku")
        self.check("½ lžičky soli", 0.5, None, "lžička", "soli")
        self.check("1 ½ lžičky škrobu", 1.5, None, "lžička", "škrobu")
        self.check("1/3 celeru", 1 / 3, None, "", "celeru")
        self.check("svazek kopru", 1, None, "svazek", "kopru")
        self.check("lžíce másla", 1, None, "lžíce", "másla")
        self.check("sůl, pepř", None, None, "", "sůl, pepř")

    def test_optional_in_brackets(self):
        p = parse_line("(několik kousků slaniny)")
        self.assertTrue(p["optional"])
        self.assertEqual(p["name"], "několik kousků slaniny")


class Sections(unittest.TestCase):
    def test_sections(self):
        self.assertEqual(section_of("sůl, pepř"), "pantry")
        self.assertEqual(section_of("hladké mouky"), "pantry")
        self.assertEqual(section_of("olivového oleje"), "pantry")
        self.assertEqual(section_of("mletého hovězího masa"), "Maso a ryby")  # not "mletá" spice
        self.assertEqual(section_of("smetany ke šlehání"), "Mléčné a vejce")
        self.assertEqual(section_of("parmezán"), "Mléčné a vejce")
        self.assertEqual(section_of("cibule"), "Zelenina a ovoce")
        self.assertEqual(section_of("plechovka krájených rajčat"), "Konzervy, sklenice, mražené")
        self.assertEqual(section_of("rýže"), "Trvanlivé a ostatní")

    def test_word_parts_do_not_mislead(self):
        self.assertEqual(section_of("jarní cibulka"), "Zelenina a ovoce")  # ci-BULK-a
        self.assertEqual(section_of("kukuřičného škrobu"), "pantry")  # ku-KUŘ-ičný
        self.assertEqual(section_of("kukuřice"), "Konzervy, sklenice, mražené")
        self.assertEqual(section_of("kuřecího vývaru"), "Maso a ryby")
        self.assertEqual(section_of("vlažné vody"), "pantry")


class Build(unittest.TestCase):
    def test_merges_same_ingredient_and_drops_pantry(self):
        shop = build([
            {"title": "A", "ingredients": ["500 g brambor", "1 cibule", "sůl, pepř", "Těsto:", "voda z vaření"]},
            {"title": "B", "ingredients": ["1 kg brambor", "2 cibule", "2 lžíce olivového oleje"]},
        ])
        items = {i["name"]: i for s in shop["sections"] for i in s["items"]}
        self.assertEqual(items["brambor"]["amount"], "1,5 kg")
        self.assertEqual(items["brambor"]["recipes"], ["A", "B"])
        self.assertEqual(items["cibule"]["amount"], "3")
        names = " ".join(items)
        self.assertNotIn("sůl", names)
        self.assertNotIn("oleje", names)
        self.assertNotIn("Těsto", names)
        self.assertNotIn("voda", names)
        self.assertNotIn("pantry", shop)

    def test_ranges_add_up(self):
        shop = build([{"title": "A", "ingredients": ["2-3 mrkve"]}, {"title": "B", "ingredients": ["1 mrkve"]}])
        self.assertEqual(shop["sections"][0]["items"][0]["amount"], "3–4")

    def test_empty(self):
        self.assertEqual(build([])["sections"], [])

    def test_fmt_amount(self):
        self.assertEqual(fmt_amount(1500, None, "ml"), "1,5 l")
        self.assertEqual(fmt_amount(250, None, "g"), "250 g")
        self.assertEqual(fmt_amount(0.5, None, "lžička"), "0,5 lžička")


if __name__ == "__main__":
    unittest.main()
