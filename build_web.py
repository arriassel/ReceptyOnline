"""Build the light version: ONE self-contained file, index.html (no server, no Python needed to use it).

    python build_web.py          lunch recipes only (what the planner picks from)
    python build_web.py --all    every imported recipe, desserts included

Run it again after changing recipes. Votes and history stay in each user's browser.
"""
import hashlib
import json
import sys

from receptyapp import importer, shopping
from receptyapp.db import DEFAULT_SETTINGS, EXPLORE, ROOT

OUT = ROOT / "index.html"  # repository root: that is where GitHub Pages looks
FIELDS = ["title", "source", "category", "subcategory", "status", "portions", "minutes",
          "ingredients", "steps", "notes", "structured", "difficulty", "key"]
WORD = r"[\p{L}\p{N}_]"


def stable_id(key):
    """Same recipe -> same id in every build, so saved votes keep pointing at the right recipe."""
    return int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:12], 16)  # 48 bits: exact in JS


def js_regex(pattern):
    r"""Python's \w and \b know Czech letters, JavaScript's don't – spell them out."""
    src = pattern if isinstance(pattern, str) else pattern.pattern
    boundary = f"(?:(?<={WORD})(?!{WORD})|(?<!{WORD})(?={WORD}))"
    return src.replace(r"\w", WORD).replace(r"\b", boundary)


def collect(all_categories=False):
    out, seen = [], set()
    for r in (*importer.scan_folder(), *importer.load_json_recipes(importer.EASY_FILE, "added"),
              *importer.load_json_recipes(importer.IDEAS_FILE, "idea")):
        if r["key"] in seen or not (all_categories or r["category"] in DEFAULT_SETTINGS["meal_categories"]):
            continue
        seen.add(r["key"])
        out.append({"id": stable_id(r["key"]), **{f: r[f] for f in FIELDS}})
    return sorted(out, key=lambda r: (r["category"], r["subcategory"], r["title"]))


def rules():
    return {
        "units": shopping.UNITS,
        "skip": js_regex(shopping.SKIP_RE),
        "pantry": js_regex(shopping.PANTRY_RE),
        "not_pantry": js_regex(shopping.NOT_PANTRY_RE),
        "sections": [[name, js_regex(rx)] for name, rx in shopping.SECTIONS],
        "section_order": shopping.SECTION_ORDER,
        "other": shopping.OTHER,
        "explore": EXPLORE,
    }


def render(recipes):
    def static(name):
        return (ROOT / "static" / name).read_text(encoding="utf-8")

    data = json.dumps({"recipes": recipes, "rules": rules(), "settings": DEFAULT_SETTINGS},
                      ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = static("index.html")
    for old, new in (
        ('<link rel="stylesheet" href="/static/style.css">',
         f'<meta name="robots" content="noindex">\n<style>\n{static("style.css")}</style>'),
        ('<script src="/static/app.js"></script>',
         "<noscript>Tahle stránka potřebuje JavaScript. Pokud ji vidíš v náhledu e-mailu, "
         "ulož přílohu a otevři ji v prohlížeči.</noscript>\n"
         f"<script>window.DATA={data}</script>\n<script>\n{static('local.js')}</script>\n"
         f"<script>\n{static('app.js')}</script>"),
    ):
        if page.count(old) != 1:
            raise SystemExit(f"static/index.html changed, cannot find: {old}")
        page = page.replace(old, new)
    return page


def main():
    recipes = collect("--all" in sys.argv)
    OUT.write_text(render(recipes), encoding="utf-8", newline="\n")
    print(f"{OUT}  –  {len(recipes)} recipes, {OUT.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
