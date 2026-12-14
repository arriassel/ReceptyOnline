"""Human-readable log of what was chosen / passed over / voted, plus a taste summary.

Written to data/decisions.md after every send and vote, so it can be read (also by Claude)
when suggesting new recipe ideas in data/ideas.json.
"""
from collections import Counter

from . import db, planner

DECISIONS_FILE = db.STATE_DIR / "decisions.md"


def _names(items, limit=25):
    items = list(items)
    s = ", ".join(items[:limit])
    return s + (f" … (+{len(items) - limit})" if len(items) > limit else "") if items else "–"


def build(conn):
    hist = planner.history(conn)  # newest first
    recipes = planner.load_recipes(conn)
    chosen = [s["chosen"] for p in hist for s in p["slots"] if s["chosen"]]
    by_src = Counter(r["source"] for r in chosen)
    by_diff = Counter(r["difficulty_effective"] for r in chosen)
    by_cat = Counter(planner.category_path(r) for r in chosen)

    liked = sorted((r for r in recipes if r["net"] > 0), key=lambda r: -r["net"])
    disliked = sorted((r for r in recipes if r["net"] < 0), key=lambda r: r["net"])
    passed = sorted((r for r in recipes if r["passed"] >= 2), key=lambda r: -r["passed"])
    ideas_chosen = [r["title"] for r in chosen if r["source"] == "idea"]
    ideas_passed = [r["title"] for p in hist for s in p["slots"] for r in s["passed"] if r["source"] == "idea"]

    lines = [
        "# Záznam rozhodnutí",
        "",
        "_Generuje ReceptyApp po každém odeslání a hlasování – needitovat ručně._",
        "",
        "## Shrnutí chutí",
        "",
        f"- Odeslaných plánů: {len(hist)} · vybraných jídel: {len(chosen)}",
        f"- Vybráno podle zdroje: " + (", ".join(f"{k} {v}" for k, v in by_src.most_common()) or "–"),
        f"- Vybráno podle náročnosti: " + (", ".join(f"{k} {v}" for k, v in by_diff.most_common()) or "–"),
        f"- Vybráno podle kategorie: " + (", ".join(f"{k} {v}" for k, v in by_cat.most_common()) or "–"),
        f"- Oblíbené (čisté hlasy): " + _names(f"{r['title']} (+{r['net']})" for r in liked),
        f"- Neoblíbené (čisté hlasy): " + _names(f"{r['title']} ({r['net']})" for r in disliked),
        f"- Často přeskočené: " + _names(f"{r['title']} (×{r['passed']})" for r in passed),
        f"- Vybrané nové nápady: " + _names(ideas_chosen),
        f"- Přeskočené nové nápady: " + _names(dict.fromkeys(ideas_passed)),
        "",
        "## Záznam (nejnovější nahoře)",
        "",
    ]
    for p in hist:
        lines.append(f"### {p['sent_at'][:16].replace('T', ' ')} – plán {p['id']}")
        for s in p["slots"]:
            ch = s["chosen"]
            ch_txt = f"**{ch['title']}** ({ch['source']}, {ch['difficulty_effective']})" if ch else "_nic_"
            lines.append(f"- {s['label']}: {ch_txt} · přeskočeno: {_names(r['title'] for r in s['passed'])}")
        lines.append("")
    if not hist:
        lines.append("_Zatím nic neodesláno._")

    votes = conn.execute(
        "SELECT v.created, v.value, r.title FROM votes v JOIN recipes r ON r.id = v.recipe_id "
        "ORDER BY v.created DESC LIMIT 100").fetchall()
    lines += ["", "## Poslední hlasy", ""]
    lines += [f"- {v['created'][:16].replace('T', ' ')} {'👍' if v['value'] > 0 else '👎'} {v['title']}"
              for v in votes] or ["_Zatím žádné hlasy._"]
    return "\n".join(lines) + "\n"


def write(conn):
    DECISIONS_FILE.write_text(build(conn), encoding="utf-8")
