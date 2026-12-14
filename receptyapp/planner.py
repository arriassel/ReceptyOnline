"""Pick recipe options for a plan. Rules are described in plan.md."""
import json
import random
from datetime import datetime

from . import db, emailer, shopping

DIFFICULTY_SETS = {
    "any": {"easy", "medium", "complex"},
    "easy": {"easy"},
    "notcomplex": {"easy", "medium"},
    "medium": {"medium"},
    "complex": {"complex"},
}


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def days_since(iso):
    return (datetime.now() - datetime.fromisoformat(iso)).days


def category_path(r):
    return r["category"] + (" / " + r["subcategory"] if r["subcategory"] else "")


def matches(r, slot, settings):
    if not r["active"] or r["missing"] or r["net"] <= -2:
        return False
    if r["category"] not in settings["meal_categories"]:
        return False
    if r["status"] == "untested" and not settings["include_untested"]:
        return False
    if r["status"] == "soso" and not settings["include_soso"]:
        return False
    cat = slot.get("category") or ""
    path = category_path(r)
    if cat and not (path == cat or path.startswith(cat + " / ")):
        return False
    if r["difficulty_effective"] not in DIFFICULTY_SETS.get(slot.get("difficulty", "any"), DIFFICULTY_SETS["any"]):
        return False
    src = slot.get("source", "any")
    if r["subcategory"] == db.EXPLORE:  # only when the meal asks for this section by name
        return cat == path and src in ("any", r["source"])
    if src == "any":  # new ideas only come in through their own option (see pick_options)
        return r["source"] != "idea"
    return r["source"] == src


def weight(r):
    w = 1.5 ** max(-1, min(3, r["net"]))
    w *= 0.8 ** min(r.get("passed", 0), 4)  # offered before but you picked something else
    return w * {"untested": 0.8, "soso": 0.5}.get(r["status"], 1.0)


def passed_counts(conn):
    """How many times each recipe was offered in a sent plan but not chosen."""
    counts = {}
    for row in conn.execute("SELECT slots FROM plans WHERE status = 'sent'"):
        for s in json.loads(row["slots"]):
            for rid in set(s.get("seen", s["options"])):
                if rid != s.get("chosen"):
                    counts[rid] = counts.get(rid, 0) + 1
    return counts


def load_recipes(conn):
    recipes = db.all_recipes(conn)
    passed = passed_counts(conn)
    for r in recipes:
        r["passed"] = passed.get(r["id"], 0)
    return recipes


def weighted_sample(items, k, rng):
    items, out = list(items), []
    while items and len(out) < k:
        x = rng.random() * sum(weight(i) for i in items)
        for idx, it in enumerate(items):
            x -= weight(it)
            if x <= 0:
                break
        out.append(items.pop(idx))
    return out


def pick_options(recipes, slot, k, exclude, settings, rng):
    """k options for a slot; with idea_option one of them is a never-made new idea."""
    if settings.get("idea_option") and slot.get("source", "any") == "any" and k >= 2:
        idea = _pick(recipes, {**slot, "source": "idea"}, 1, exclude, settings, rng)
        own = _pick(recipes, slot, k - len(idea), exclude | {r["id"] for r in idea}, settings, rng)
        return own + idea
    return _pick(recipes, slot, k, exclude, settings, rng)


def _pick(recipes, slot, k, exclude, settings, rng):
    cands = [r for r in recipes if r["id"] not in exclude and matches(r, slot, settings)]
    repeat_days = settings["repeat_liked_after_weeks"] * 7
    fresh = [r for r in cands if not r["last_sent"]]
    liked_due = [r for r in cands
                 if r["last_sent"] and r["net"] > 0 and days_since(r["last_sent"]) >= repeat_days]
    picks = weighted_sample(fresh + liked_due, k, rng)
    if len(picks) < k:  # nothing new left: fall back to the longest-ago sent ones
        got = {r["id"] for r in picks}
        rest = sorted((r for r in cands if r["last_sent"] and r["id"] not in got), key=lambda r: r["last_sent"])
        picks += rest[: k - len(picks)]
    return picks


# ---------- plans ----------

def _load(conn, plan_id):
    row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    if not row:
        raise KeyError(f"Plán {plan_id} neexistuje.")
    p = dict(row)
    p["slots"] = json.loads(p["slots"])
    return p


def _save_slots(conn, plan_id, slots):
    conn.execute("UPDATE plans SET slots = ? WHERE id = ?", (json.dumps(slots, ensure_ascii=False), plan_id))
    conn.commit()


def summary(r):
    keep = ["id", "title", "category", "subcategory", "source", "status", "portions", "minutes",
            "difficulty_effective", "net", "ups", "downs", "last_sent", "times_sent", "structured"]
    return {k: r.get(k) for k in keep}


def view(conn, plan_id):
    p = _load(conn, plan_id)
    by_id = {r["id"]: r for r in db.all_recipes(conn)}
    for s in p["slots"]:
        s["options_full"] = [summary(by_id[i]) for i in s["options"] if i in by_id]
    chosen = db.get_recipes(conn, [s["chosen"] for s in p["slots"] if s.get("chosen")])
    p["shopping"] = shopping.build(chosen)
    return p


def current_draft(conn):
    row = conn.execute("SELECT id FROM plans WHERE status = 'draft' ORDER BY id DESC LIMIT 1").fetchone()
    return view(conn, row["id"]) if row else None


def generate(conn):
    settings = db.get_settings(conn)
    recipes = load_recipes(conn)
    rng = random.Random()
    used, slots = set(), []
    for s in settings["slots"]:
        opts = pick_options(recipes, s, settings["options_per_slot"], used, settings, rng)
        ids = [r["id"] for r in opts]
        used.update(ids)
        slots.append({**s, "options": ids, "seen": list(ids), "chosen": ids[0] if ids else None})
    conn.execute("DELETE FROM plans WHERE status = 'draft'")
    cur = conn.execute("INSERT INTO plans(created, status, slots) VALUES(?, 'draft', ?)",
                       (now_iso(), json.dumps(slots, ensure_ascii=False)))
    conn.commit()
    return view(conn, cur.lastrowid)


def reroll(conn, plan_id, slot_i):
    p = _load(conn, plan_id)
    settings = db.get_settings(conn)
    slots = p["slots"]
    slot = slots[slot_i]
    others = {i for j, s in enumerate(slots) if j != slot_i for i in s["options"]}
    recipes = load_recipes(conn)
    rng = random.Random()
    k = settings["options_per_slot"]
    opts = pick_options(recipes, slot, k, others | set(slot["seen"]), settings, rng)
    if not opts:  # went through everything: start over, but still not the current ones
        slot["seen"] = []
        opts = pick_options(recipes, slot, k, others | set(slot["options"]), settings, rng)
    ids = [r["id"] for r in opts]
    if ids:
        slot["options"], slot["chosen"] = ids, ids[0]
        slot["seen"] = slot["seen"] + ids
    _save_slots(conn, plan_id, slots)
    return view(conn, plan_id)


def choose(conn, plan_id, slot_i, recipe_id):
    p = _load(conn, plan_id)
    slot = p["slots"][slot_i]
    if recipe_id not in slot["options"]:
        slot["options"] = [recipe_id] + slot["options"]
    slot["chosen"] = recipe_id
    _save_slots(conn, plan_id, p["slots"])
    return view(conn, plan_id)


def add_slot(conn, plan_id, slot):
    p = _load(conn, plan_id)
    settings = db.get_settings(conn)
    used = {i for s in p["slots"] for i in s["options"]}
    opts = pick_options(load_recipes(conn), slot, settings["options_per_slot"], used, settings, random.Random())
    ids = [r["id"] for r in opts]
    p["slots"].append({**slot, "options": ids, "seen": list(ids), "chosen": ids[0] if ids else None})
    _save_slots(conn, plan_id, p["slots"])
    return view(conn, plan_id)


def remove_slot(conn, plan_id, slot_i):
    p = _load(conn, plan_id)
    p["slots"].pop(slot_i)
    _save_slots(conn, plan_id, p["slots"])
    return view(conn, plan_id)


def send(conn, plan_id):
    p = view(conn, plan_id)
    if p["status"] != "draft":
        raise ValueError("Tento plán už byl odeslán.")
    ids = [s["chosen"] for s in p["slots"] if s.get("chosen")]
    if not ids:
        raise ValueError("Není vybraný žádný recept.")
    recipes = db.get_recipes(conn, ids)
    sent_at = now_iso()
    filename = emailer.write_email(p, recipes, p["shopping"], sent_at)
    conn.execute("UPDATE plans SET status = 'sent', sent_at = ?, email_file = ? WHERE id = ?",
                 (sent_at, filename, plan_id))
    conn.executemany("INSERT INTO sent_items(plan_id, recipe_id, sent_at) VALUES(?, ?, ?)",
                     [(plan_id, rid, sent_at) for rid in ids])
    conn.commit()
    return {"plan_id": plan_id, "email_file": filename, "url": "/outbox/" + filename}


def history(conn):
    out = []
    by_id = {r["id"]: r for r in db.all_recipes(conn)}
    for row in conn.execute("SELECT * FROM plans WHERE status = 'sent' ORDER BY sent_at DESC"):
        ids = [r["recipe_id"] for r in conn.execute(
            "SELECT recipe_id FROM sent_items WHERE plan_id = ?", (row["id"],))]
        slots = []
        for s in json.loads(row["slots"]):
            shown = list(dict.fromkeys(s.get("seen", s["options"])))
            slots.append({
                "label": s.get("label", ""),
                "chosen": summary(by_id[s["chosen"]]) if s.get("chosen") in by_id else None,
                "passed": [summary(by_id[i]) for i in shown if i != s.get("chosen") and i in by_id],
            })
        out.append({"id": row["id"], "sent_at": row["sent_at"], "email_file": row["email_file"],
                    "recipes": [summary(by_id[i]) for i in ids if i in by_id], "slots": slots})
    return out
