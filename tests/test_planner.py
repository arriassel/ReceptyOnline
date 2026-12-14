"""Picking rules (see plan.md → Rules) on a small synthetic recipe set."""
import json
import unittest

from helpers import IsolatedTestCase, add_recipe

from receptyapp import db, decisions, planner

MAIN = {"label": "Hlavní", "category": "Hlavní jídla", "difficulty": "any", "source": "any"}
SOUP = {"label": "Polévka", "category": "Polévky", "difficulty": "any", "source": "any"}


class PlannerTest(IsolatedTestCase):
    def settings(self, **kw):
        s = {"slots": [MAIN], "options_per_slot": 3, "idea_option": False}
        s.update(kw)
        db.save_settings(self.conn, s)

    def mains(self, n, **kw):
        self._n = getattr(self, "_n", 0) + n
        return [add_recipe(self.conn, f"Jídlo {i}", **kw) for i in range(self._n - n, self._n)]

    def offered(self, plan):
        return [i for s in plan["slots"] for i in s["options"]]

    def send_with(self, recipe_ids, when=None):
        """Send a plan whose slots chose exactly these recipes."""
        slots = [{**MAIN, "options": [r], "seen": [r], "chosen": r} for r in recipe_ids]
        cur = self.conn.execute("INSERT INTO plans(created, status, slots) VALUES('x', 'draft', ?)", (json.dumps(slots),))
        self.conn.commit()
        planner.send(self.conn, cur.lastrowid)
        if when:
            self.conn.execute("UPDATE sent_items SET sent_at = ? WHERE plan_id = ?", (when, cur.lastrowid))
            self.conn.commit()


class Generate(PlannerTest):
    def test_slots_options_and_no_duplicates(self):
        self.mains(10)
        add_recipe(self.conn, "Polévka 1", category="Polévky")
        add_recipe(self.conn, "Polévka 2", category="Polévky")
        self.settings(slots=[MAIN, MAIN, SOUP])
        p = planner.generate(self.conn)
        self.assertEqual(len(p["slots"]), 3)
        self.assertEqual([len(s["options"]) for s in p["slots"]], [3, 3, 2])
        ids = self.offered(p)
        self.assertEqual(len(ids), len(set(ids)), "no recipe offered twice")
        self.assertTrue(all(s["chosen"] == s["options"][0] for s in p["slots"]))
        soups = {r["id"] for r in db.all_recipes(self.conn) if r["category"] == "Polévky"}
        self.assertTrue(set(p["slots"][2]["options"]) <= soups)

    def test_only_meal_categories_are_picked(self):
        add_recipe(self.conn, "Dort", category="Dezerty")
        self.settings(slots=[{**MAIN, "category": ""}])  # slot allows any category …
        p = planner.generate(self.conn)
        self.assertEqual(self.offered(p), [], "… but desserts are never lunch")

    def test_difficulty_and_source_filters(self):
        easy = add_recipe(self.conn, "Snadné", difficulty="easy")
        add_recipe(self.conn, "Těžké", difficulty="complex")
        added = add_recipe(self.conn, "Běžné", source="added", difficulty="medium")
        self.settings(slots=[{**MAIN, "difficulty": "easy"}])
        self.assertEqual(self.offered(planner.generate(self.conn)), [easy])
        self.settings(slots=[{**MAIN, "source": "added"}])
        self.assertEqual(self.offered(planner.generate(self.conn)), [added])

    def test_difficulty_override_is_used(self):
        rid = add_recipe(self.conn, "Těžké", difficulty="complex")
        self.conn.execute("UPDATE recipes SET difficulty_override = 'easy' WHERE id = ?", (rid,))
        self.settings(slots=[{**MAIN, "difficulty": "easy"}])
        self.assertEqual(self.offered(planner.generate(self.conn)), [rid])

    def test_excluded_recipes(self):
        ok = add_recipe(self.conn, "OK")
        add_recipe(self.conn, "Vypnuté", active=0)
        add_recipe(self.conn, "Chybí", missing=1)
        bad = add_recipe(self.conn, "Nechutná")
        for _ in range(2):
            self.conn.execute("INSERT INTO votes(recipe_id, value, created) VALUES(?, -1, 'x')", (bad,))
        untested = add_recipe(self.conn, "Nevyzkoušené", status="untested")
        self.conn.commit()
        self.settings(include_untested=False)
        self.assertEqual(self.offered(planner.generate(self.conn)), [ok])
        self.settings(include_untested=True)
        self.assertEqual(set(self.offered(planner.generate(self.conn))), {ok, untested})

    def test_new_idea_option(self):
        own = self.mains(5)
        idea = add_recipe(self.conn, "Nápad", source="idea")
        self.settings(idea_option=True)
        opts = planner.generate(self.conn)["slots"][0]["options"]
        self.assertEqual(len(opts), 3)
        self.assertEqual(opts[-1], idea, "last option is the new idea")
        self.assertTrue(set(opts[:-1]) <= set(own))
        self.settings(idea_option=False)
        self.assertNotIn(idea, planner.generate(self.conn)["slots"][0]["options"])

    def test_something_new_section_is_never_offered_by_itself(self):
        own = self.mains(3)
        new = [add_recipe(self.conn, f"Nové {s}", source=s, subcategory=db.EXPLORE) for s in ("added", "idea")]
        self.settings(options_per_slot=5, idea_option=True)
        p = planner.generate(self.conn)
        self.assertEqual(set(self.offered(p)), set(own))
        p = planner.choose(self.conn, p["id"], 0, new[0])  # … but can be put into the plan
        self.assertEqual(p["slots"][0]["chosen"], new[0])
        self.settings(slots=[{**MAIN, "category": "Hlavní jídla / " + db.EXPLORE}], options_per_slot=5)
        self.assertEqual(set(self.offered(planner.generate(self.conn))), set(new))

    def test_generate_replaces_old_draft(self):
        self.mains(3)
        self.settings()
        planner.generate(self.conn)
        p2 = planner.generate(self.conn)
        drafts = self.conn.execute("SELECT id FROM plans WHERE status = 'draft'").fetchall()
        self.assertEqual([d["id"] for d in drafts], [p2["id"]])


class History(PlannerTest):
    def test_never_sent_first(self):
        ids = self.mains(6)
        self.settings()
        self.send_with(ids[:3])
        for _ in range(5):
            self.assertTrue(set(self.offered(planner.generate(self.conn))) <= set(ids[3:]))

    def test_falls_back_to_oldest_sent_when_nothing_new(self):
        a, b, c, d = self.mains(4)
        self.settings(options_per_slot=2)
        self.send_with([a], when="2026-01-01T10:00:00")
        self.send_with([b], when="2026-06-01T10:00:00")
        self.send_with([c, d], when="2026-12-01T10:00:00")
        self.assertEqual(set(self.offered(planner.generate(self.conn))), {a, b})

    def test_liked_recipe_returns_after_n_weeks(self):
        liked, other = self.mains(2)
        new = self.mains(5)
        self.conn.execute("INSERT INTO votes(recipe_id, value, created) VALUES(?, 1, 'x')", (liked,))
        self.conn.commit()
        self.settings(options_per_slot=6, repeat_liked_after_weeks=8)  # exactly 5 new + 1 liked
        self.send_with([liked, other], when="2020-01-01T10:00:00")
        offered = self.offered(planner.generate(self.conn))
        self.assertIn(liked, offered, "liked + long ago -> may come back")
        self.assertNotIn(other, offered, "not liked -> only when nothing new is left")
        self.assertTrue(set(new) <= set(offered))

    def test_liked_recipe_not_back_too_soon(self):
        liked = self.mains(1)[0]
        self.mains(5)
        self.conn.execute("INSERT INTO votes(recipe_id, value, created) VALUES(?, 1, 'x')", (liked,))
        self.conn.commit()
        self.settings(options_per_slot=5, repeat_liked_after_weeks=8)
        self.send_with([liked])  # just now
        self.assertNotIn(liked, self.offered(planner.generate(self.conn)))

    def test_passed_over_counts(self):
        a, b, c = self.mains(3)
        slots = [{**MAIN, "options": [a, b], "seen": [a, b, c], "chosen": a}]
        self.conn.execute("INSERT INTO plans(created, status, slots) VALUES('x', 'sent', ?)", (json.dumps(slots),))
        self.assertEqual(planner.passed_counts(self.conn), {b: 1, c: 1})


class Editing(PlannerTest):
    def test_reroll_gives_new_options_not_used_elsewhere(self):
        self.mains(12)
        self.settings(slots=[MAIN, MAIN])
        p = planner.generate(self.conn)
        before0, other = set(p["slots"][0]["options"]), set(p["slots"][1]["options"])
        p = planner.reroll(self.conn, p["id"], 0)
        after0 = set(p["slots"][0]["options"])
        self.assertEqual(len(after0), 3)
        self.assertFalse(after0 & before0)
        self.assertFalse(after0 & other)

    def test_reroll_starts_over_when_exhausted(self):
        self.mains(3)
        self.settings()
        p = planner.generate(self.conn)
        p = planner.reroll(self.conn, p["id"], 0)  # nothing new left
        self.assertEqual(len(p["slots"][0]["options"]), 3)

    def test_choose_any_recipe_and_add_remove_slot(self):
        ids = self.mains(5)
        self.settings(options_per_slot=1)
        p = planner.generate(self.conn)
        extra = next(i for i in ids if i not in p["slots"][0]["options"])
        p = planner.choose(self.conn, p["id"], 0, extra)
        self.assertEqual(p["slots"][0]["chosen"], extra)
        self.assertIn(extra, p["slots"][0]["options"])
        p = planner.add_slot(self.conn, p["id"], MAIN)
        self.assertEqual(len(p["slots"]), 2)
        p = planner.remove_slot(self.conn, p["id"], 1)
        self.assertEqual(len(p["slots"]), 1)
        self.assertTrue(p["shopping"]["sections"])


class Send(PlannerTest):
    def test_send_writes_email_history_and_decisions(self):
        self.mains(4)
        add_recipe(self.conn, "Nápad", source="idea")
        self.settings(idea_option=True)
        p = planner.generate(self.conn)
        res = planner.send(self.conn, p["id"])
        decisions.write(self.conn)
        email = (self.tmp / "outbox" / res["email_file"]).read_text(encoding="utf-8")
        chosen = db.get_recipe(self.conn, p["slots"][0]["chosen"])
        self.assertIn(chosen["title"], email)
        self.assertIn("Nákupní seznam", email)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sent_items").fetchone()[0], 1)
        with self.assertRaises(ValueError):
            planner.send(self.conn, p["id"])  # no double send
        hist = planner.history(self.conn)
        self.assertEqual(hist[0]["slots"][0]["chosen"]["id"], chosen["id"])
        self.assertEqual(len(hist[0]["slots"][0]["passed"]), 2)
        md = decisions.DECISIONS_FILE.read_text(encoding="utf-8")
        self.assertIn(f"**{chosen['title']}**", md)
        self.assertIn("Přeskočené nové nápady: Nápad", md)

    def test_send_without_choice_fails(self):
        self.settings()
        p = planner.generate(self.conn)  # no recipes at all
        with self.assertRaises(ValueError):
            planner.send(self.conn, p["id"])


if __name__ == "__main__":
    unittest.main()
