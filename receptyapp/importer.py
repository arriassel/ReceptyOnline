"""Import recipes from the `recepty` folder (.docx) and the bundled easy recipes."""
import html
import json
import re
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path

from .db import ROOT

RECEPTY_DIR = ROOT / "recepty"
EASY_FILE = ROOT / "data" / "easy_recipes.json"
IDEAS_FILE = ROOT / "data" / "ideas.json"

# Folders that are not "dishes" (baby-led weaning notes etc.). Matched on the first path part.
SKIP_TOP_FOLDERS = {"000 BLW", "000_Inspirace z Pick up Limes"}

# Collections / notes, not single recipes (their good lunch recipes are restructured in easy_recipes.json).
SKIP_FILES = {"KUCHAŘKA PRO DCERU.docx", "KUCHAŘKA.docx", "Nakoupit v Číně.docx", "Nápady na dorty.docx",
              "Přírodní barviva do dezertů.docx", "Vzorované dorty a dezerty.docx"}

# Special "000_" folders -> status, and where their recipes belong when the doc doesn't say.
STATUS_FOLDERS = {
    "000_Recepty na vyzkoušení": "untested",
    "000_Buď zlepšit, nebo smazat": "soso",
    "000_Aktuálně k pečení, vaření": "ok",
    "000_Recepty na přepsání (vyzkoušené)": "ok",
}
SUBFOLDER_CATEGORY = {
    "Slaná jídla": "Hlavní jídla",
    "Sladké dezerty": "Dezerty",
}

KNOWN_CATEGORIES = {
    "Hlavní jídla", "Polévky", "Saláty", "Přílohy", "Dezerty", "Pečivo", "Nápoje",
    "Pomazánky, dipy", "Předkrmy, malá jídla", "Slané zobání", "Ostatní",
    "Zavařování, nakládání, atd", "MIMI verze",
}

ING_RE = re.compile(r"^\s*(ingredience|suroviny|ingredients)\s*:?\s*(.*)$", re.I)
STEPS_RE = re.compile(r"^\s*(postup|příprava|method|instructions|directions)\s*:?\s*(.*)$", re.I)
PORTIONS_RE = re.compile(r"\b\d+\s*(porc|kus|ks\b|plech|form)|\bforma\b|\bplech\b", re.I)
NOTE_RE = re.compile(r"^\s*\*|^\s*(inspirace|zdroj|pozn)", re.I)

# Things in the steps that make a recipe slow / demanding.
SLOW_WORDS = ["přes noc", "namoč", "kyn", "kvás", "odlež", "odpoč", "marinov",
              "hodin", "do lednice", "zamraz", "vychladn"]

FOLDER_STATUS_SUFFIX = re.compile(r"_(SO SO|NEVYZKOUŠENÝ|otestovat.*|nevyzkoušeno.*)$", re.I)


def docx_lines(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    lines = []
    for para in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        para = re.sub(r"<w:(?:br|cr)\b[^>]*/>", "<w:t>\n</w:t>", para)
        para = para.replace("<w:tab/>", "<w:t> </w:t>")
        text = "".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", para))
        lines.extend(html.unescape(text).split("\n"))
    return [re.sub(r"\s+", " ", l).strip() for l in lines]


GUESS_DESSERT = re.compile(r"cheesecake|dort|koláč|brownies|muf|pudin|pudink|zmrzlin|sorbet|čoko|"
                           r"cukroví|marcipán|pěna|bread|tiramisu|piškot|lanýž|lívan|peprmint|sladk", re.I)
GUESS_SOUP = re.compile(r"polévk|krém\b|vývar", re.I)
GUESS_MAIN = re.compile(r"svíčkov|nákyp|rizoto|risoto|curry|kuře|hovězí|vepřov|bibimbap|pasta\b|"
                        r"špagety|lasagn|pizza", re.I)


def guess_category(*texts):
    t = " ".join(texts)
    if GUESS_DESSERT.search(t):
        return "Dezerty"
    if GUESS_SOUP.search(t):
        return "Polévky"
    if GUESS_MAIN.search(t):
        return "Hlavní jídla"
    return "Ostatní"


def nice_title(raw, fallback):
    t = raw.strip(" :")
    if not t or len(t) > 70 or t[0].isdigit():
        t = fallback[:1].upper() + fallback[1:]
    if t.isupper():
        t = t.capitalize()
    return t


def parse_lines(lines, fallback_title):
    nonempty = [l.strip() for l in lines if l.strip()]
    if not nonempty:
        return None
    title = nice_title(nonempty[0], fallback_title)
    body = nonempty[1:]

    ing_i = next((i for i, l in enumerate(body) if ING_RE.match(l)), None)
    steps_i = next((i for i, l in enumerate(body) if STEPS_RE.match(l)), None)

    header = body[: ing_i if ing_i is not None else (steps_i if steps_i is not None else 0)]
    portions, doc_category, notes = "", None, []
    for l in header:
        if l in KNOWN_CATEGORIES:
            doc_category = l
        elif not portions and PORTIONS_RE.search(l) and len(l) < 40:
            portions = l
        else:
            notes.append(l)

    ingredients, steps = [], []
    structured = ing_i is not None and steps_i is not None and ing_i < steps_i
    if structured:
        rest = ING_RE.match(body[ing_i]).group(2).strip()
        ingredients = ([rest] if rest else []) + body[ing_i + 1: steps_i]
        rest = STEPS_RE.match(body[steps_i]).group(2).strip()
        step_lines = ([rest] if rest else []) + body[steps_i + 1:]
    else:
        step_lines = body[len(header):] if header else body

    for l in step_lines:
        if NOTE_RE.match(l):
            notes.append(l.lstrip("* ").strip())
        else:
            steps.append(l)

    return {
        "title": title,
        "doc_category": doc_category,
        "portions": portions,
        "ingredients": ingredients,
        "steps": steps,
        "notes": "\n".join(notes),
        "structured": structured,
    }


def complexity_of(ingredients, steps, structured):
    real_ings = [i for i in ingredients if not i.endswith(":")]
    text = " ".join(steps).lower()
    chars = len(text)
    slow = sum(1 for w in SLOW_WORDS if w in text)
    groups = sum(1 for i in ingredients if i.endswith(":"))
    score = len(real_ings) + 1.2 * len(steps) + chars / 250 + 3 * slow + 2 * groups
    if not structured:
        score = max(score, chars / 60)
    return round(score, 1)


def difficulty_of(score):
    if score <= 17:
        return "easy"
    if score <= 26:
        return "medium"
    return "complex"


def classify_path(rel: Path):
    """-> (category, subcategory, status) from the folder structure, or None to skip."""
    parts = rel.parts
    if len(parts) < 2:  # loose files in the root (meal prep notes, ...)
        return None
    top = parts[0]
    if top in SKIP_TOP_FOLDERS:
        return None
    sub_parts = parts[1:-1]
    if top in STATUS_FOLDERS:
        sub = sub_parts[0] if sub_parts else ""
        return SUBFOLDER_CATEGORY.get(sub, ""), sub, STATUS_FOLDERS[top]
    return top, " / ".join(sub_parts), "ok"


def scan_folder():
    """Yield recipe dicts for every importable .docx in recepty/."""
    skipped = []
    for path in sorted(RECEPTY_DIR.rglob("*.docx")):
        if path.name.startswith("~$") or path.name in SKIP_FILES:
            continue
        rel = path.relative_to(RECEPTY_DIR)
        cls = classify_path(rel)
        if cls is None:
            continue
        category, subcategory, status = cls
        try:
            parsed = parse_lines(docx_lines(path), FOLDER_STATUS_SUFFIX.sub("", path.stem))
        except Exception as e:  # corrupt file etc.
            skipped.append(f"{rel}: {e}")
            continue
        if not parsed:
            skipped.append(f"{rel}: empty")
            continue
        if re.search(r"SO SO", path.stem, re.I):
            status = "soso"
        elif re.search(r"NEVYZKOU|otestovat", path.stem, re.I):
            status = "untested"
        category = category or parsed["doc_category"] or guess_category(parsed["title"], path.stem)
        score = complexity_of(parsed["ingredients"], parsed["steps"], parsed["structured"])
        yield {
            "key": rel.as_posix(),
            "source": "mine",
            "title": parsed["title"],
            "category": category,
            "subcategory": subcategory,
            "status": status,
            "portions": parsed["portions"],
            "minutes": None,
            "ingredients": parsed["ingredients"],
            "steps": parsed["steps"],
            "notes": parsed["notes"],
            "structured": parsed["structured"],
            "complexity": score,
            "difficulty": difficulty_of(score),
        }
    scan_folder.skipped = skipped


def slugify(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def load_json_recipes(path, source):
    """Recipes kept as JSON: data/easy_recipes.json ('added') and data/ideas.json ('idea')."""
    if not path.exists():
        return
    for r in json.loads(path.read_text(encoding="utf-8")):
        score = complexity_of(r["ingredients"], r["steps"], True)
        yield {
            "key": f"{source}:" + slugify(r["title"]),
            "source": source,
            "title": r["title"],
            "category": r["category"],
            "subcategory": r.get("subcategory", "Rychlé a jednoduché" if source == "added" else "Nové nápady"),
            "status": "ok",
            "portions": r.get("portions", ""),
            "minutes": r.get("minutes"),
            "ingredients": r["ingredients"],
            "steps": r["steps"],
            "notes": r.get("notes", ""),
            "structured": True,
            "complexity": score,
            "difficulty": r.get("difficulty") or difficulty_of(score),
        }


COLUMNS = ["source", "title", "category", "subcategory", "status", "portions", "minutes",
           "ingredients", "steps", "notes", "structured", "complexity", "difficulty"]


def rescan(conn):
    """Upsert all recipes. Votes, history, overrides and on/off switches are kept."""
    now = datetime.now().isoformat(timespec="seconds")
    seen, added, updated = set(), 0, 0
    for r in list(scan_folder()) + list(load_json_recipes(EASY_FILE, "added")) \
            + list(load_json_recipes(IDEAS_FILE, "idea")):
        if r["key"] in seen:
            continue
        seen.add(r["key"])
        vals = [json.dumps(r[c], ensure_ascii=False) if c in ("ingredients", "steps") else r[c]
                for c in COLUMNS]
        existing = conn.execute("SELECT id FROM recipes WHERE key = ?", (r["key"],)).fetchone()
        if existing:
            conn.execute(
                f"UPDATE recipes SET {', '.join(c + ' = ?' for c in COLUMNS)}, missing = 0, "
                "imported_at = ? WHERE id = ?", vals + [now, existing["id"]])
            updated += 1
        else:
            conn.execute(
                f"INSERT INTO recipes(key, {', '.join(COLUMNS)}, imported_at) "
                f"VALUES(?, {', '.join('?' * len(COLUMNS))}, ?)", [r["key"]] + vals + [now])
            added += 1
    # Recipes whose file disappeared stay in history but are never picked.
    missing = 0
    for row in conn.execute("SELECT id, key FROM recipes"):
        if row["key"] not in seen:
            conn.execute("UPDATE recipes SET missing = 1 WHERE id = ?", (row["id"],))
            missing += 1
    conn.commit()
    return {"added": added, "updated": updated, "missing": missing,
            "skipped": getattr(scan_folder, "skipped", []),
            "unsupported_doc_files": sum(1 for _ in RECEPTY_DIR.rglob("*.doc"))}
