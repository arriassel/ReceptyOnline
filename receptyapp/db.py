"""SQLite storage: recipes, votes, plans and send history."""
import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"  # bundled recipe JSON files live here
# Where the app's state goes (database, decisions.md, outbox). Override with RECEPTYAPP_STATE,
# e.g. for tests or trying things out without touching the real history.
STATE_DIR = Path(os.environ["RECEPTYAPP_STATE"]) if os.environ.get("RECEPTYAPP_STATE") else DATA_DIR
DB_PATH = STATE_DIR / "receptyapp.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,          -- relative file path, or 'easy:<slug>'
    source TEXT NOT NULL,              -- 'mine' (recepty folder) | 'added' (common easy recipes)
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    subcategory TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok', -- ok | untested | soso
    portions TEXT NOT NULL DEFAULT '',
    minutes INTEGER,
    ingredients TEXT NOT NULL DEFAULT '[]',
    steps TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    structured INTEGER NOT NULL DEFAULT 1,
    complexity REAL NOT NULL DEFAULT 0,
    difficulty TEXT NOT NULL DEFAULT 'medium',
    difficulty_override TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    missing INTEGER NOT NULL DEFAULT 0,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS votes (
    id INTEGER PRIMARY KEY,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id),
    value INTEGER NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY,
    created TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',  -- draft | sent
    slots TEXT NOT NULL,                   -- JSON list of slots with options / chosen
    sent_at TEXT,
    email_file TEXT
);
CREATE TABLE IF NOT EXISTS sent_items (
    plan_id INTEGER NOT NULL REFERENCES plans(id),
    recipe_id INTEGER NOT NULL REFERENCES recipes(id),
    sent_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Subcategory of recipes the planner never offers by itself: they wait in their own section
# of the Plán page (and are picked only for a meal set to exactly this category).
EXPLORE = "Chci vařit něco nového!"

DEFAULT_SETTINGS = {
    "slots": [
        {"label": "Hlavní jídlo 1", "category": "Hlavní jídla", "difficulty": "easy", "source": "any"},
        {"label": "Hlavní jídlo 2", "category": "Hlavní jídla", "difficulty": "notcomplex", "source": "any"},
        {"label": "Polévka", "category": "Polévky", "difficulty": "any", "source": "any"},
    ],
    # Only these categories are ever picked (lunch food). Desserts, drinks, MIMI verze… never.
    "meal_categories": ["Hlavní jídla", "Polévky", "Saláty"],
    "options_per_slot": 3,
    "idea_option": True,  # one option per slot is a never-made "new idea" (when one fits)
    "repeat_liked_after_weeks": 8,
    "include_untested": True,
    "include_soso": True,
    # For the future mailer – stored now, not used yet.
    "schedule": {"enabled": False, "weekdays": [4], "time": "17:00"},
    "email_to": "",
}

_SETTINGS_KEYS = set(DEFAULT_SETTINGS)


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def get_settings(conn):
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    for row in conn.execute("SELECT key, value FROM settings"):
        if row["key"] in _SETTINGS_KEYS:
            s[row["key"]] = json.loads(row["value"])
    return s


def save_settings(conn, new):
    for k, v in new.items():
        if k in _SETTINGS_KEYS:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, json.dumps(v, ensure_ascii=False)),
            )
    conn.commit()
    return get_settings(conn)


RECIPE_STATS_SQL = """
SELECT r.*,
       COALESCE(v.net, 0)   AS net,
       COALESCE(v.ups, 0)   AS ups,
       COALESCE(v.downs, 0) AS downs,
       s.last_sent,
       COALESCE(s.times, 0) AS times_sent
FROM recipes r
LEFT JOIN (SELECT recipe_id, SUM(value) AS net,
                  SUM(value > 0) AS ups, SUM(value < 0) AS downs
           FROM votes GROUP BY recipe_id) v ON v.recipe_id = r.id
LEFT JOIN (SELECT recipe_id, MAX(sent_at) AS last_sent, COUNT(*) AS times
           FROM sent_items GROUP BY recipe_id) s ON s.recipe_id = r.id
"""


def recipe_dict(row, full=False):
    d = dict(row)
    d["difficulty_effective"] = d.get("difficulty_override") or d["difficulty"]
    d["ingredients"] = json.loads(d["ingredients"])
    d["steps"] = json.loads(d["steps"])
    if not full:
        d.pop("steps", None)
        d.pop("notes", None)
    return d


def all_recipes(conn, full=False):
    rows = conn.execute(RECIPE_STATS_SQL + " ORDER BY r.category, r.subcategory, r.title")
    return [recipe_dict(r, full) for r in rows]


def get_recipe(conn, rid):
    row = conn.execute(RECIPE_STATS_SQL + " WHERE r.id = ?", (rid,)).fetchone()
    return recipe_dict(row, full=True) if row else None


def get_recipes(conn, ids):
    out = []
    for rid in ids:
        r = get_recipe(conn, rid)
        if r:
            out.append(r)
    return out
