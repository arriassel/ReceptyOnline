"""Render the plan as an HTML email and save it to outbox/.

Real sending (SMTP / mail service) is not implemented yet – see plan.md.
"""
import html
import re
from datetime import datetime

from .db import DATA_DIR, ROOT, STATE_DIR

OUTBOX = ROOT / "outbox" if STATE_DIR == DATA_DIR else STATE_DIR / "outbox"

DIFF_LABEL = {"easy": "jednoduché", "medium": "střední", "complex": "náročnější"}
SOURCE_LABEL = {"mine": "náš recept", "added": "běžný recept", "idea": "nový nápad"}

E = html.escape


def _recipe_html(i, r):
    meta = " · ".join(x for x in [
        r["portions"], f"{r['minutes']} min" if r.get("minutes") else "",
        DIFF_LABEL.get(r["difficulty_effective"], ""), SOURCE_LABEL.get(r["source"], "")] if x)
    ings = "".join(
        f'<li style="list-style:none;margin:8px 0 2px -18px;font-weight:bold">{E(x)}</li>' if x.endswith(":")
        else f"<li>{E(x)}</li>" for x in r["ingredients"])
    steps = "".join(f"<li style='margin-bottom:6px'>{E(x)}</li>" for x in r["steps"])
    notes = f"<p style='color:#777;font-size:13px'>{E(r['notes'])}</p>" if r.get("notes") else ""
    return f"""
    <div style="border-top:1px solid #e5e0d8;padding:18px 0">
      <h2 style="margin:0 0 4px;font-size:20px;color:#2d2a26">{i}. {E(r['title'])}</h2>
      <div style="color:#8a8178;font-size:13px;margin-bottom:10px">{E(meta)}</div>
      {'<h3 style="font-size:14px;margin:10px 0 4px">Suroviny</h3><ul style="margin:0;padding-left:18px">' + ings + '</ul>' if ings else ''}
      <h3 style="font-size:14px;margin:14px 0 4px">Postup</h3>
      <ol style="margin:0;padding-left:18px">{steps}</ol>
      {notes}
    </div>"""


def _shopping_html(shop):
    parts = []
    for sec in shop["sections"]:
        items = "".join(
            f"<li>☐ <b>{E(it['amount'])}</b> {E(it['name'])}"
            f"<span style='color:#a09890;font-size:12px'> – {E(', '.join(it['recipes']))}</span></li>"
            for it in sec["items"])
        parts.append(f"<h3 style='font-size:14px;margin:12px 0 4px'>{E(sec['name'])}</h3>"
                     f"<ul style='margin:0;padding-left:4px;list-style:none'>{items}</ul>")
    return "".join(parts) + "<p style='color:#a09890;font-size:12px'>Sůl, mouka, olej a koření nejsou uvedeny.</p>"


def render(plan, recipes, shop, sent_at):
    when = datetime.fromisoformat(sent_at)
    titles = ", ".join(r["title"] for r in recipes)
    subject = f"Recepty {when:%d. %m. %Y}: {titles}"
    overview = "".join(
        f"<li><b>{E(s.get('label', ''))}:</b> {E(next((r['title'] for r in recipes if r['id'] == s['chosen']), '–'))}</li>"
        for s in plan["slots"] if s.get("chosen"))
    body = "".join(_recipe_html(i, r) for i, r in enumerate(recipes, 1))
    return subject, f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{E(subject)}</title></head>
<body style="margin:0;background:#f6f3ee;font-family:Segoe UI,Arial,sans-serif;color:#2d2a26">
<div style="max-width:680px;margin:0 auto;background:#fff;padding:28px 32px">
  <div style="font-size:12px;color:#a09890">Předmět: {E(subject)}</div>
  <h1 style="font-size:26px;margin:8px 0 4px">Jídelníček · {when:%d. %m. %Y}</h1>
  <ul style="padding-left:18px">{overview}</ul>
  <div style="background:#f6f3ee;border-radius:8px;padding:6px 18px 16px;margin:18px 0">
    <h2 style="font-size:18px;margin:12px 0 0">Nákupní seznam</h2>
    {_shopping_html(shop)}
  </div>
  {body}
</div></body></html>"""


def write_email(plan, recipes, shop, sent_at):
    OUTBOX.mkdir(exist_ok=True)
    subject, page = render(plan, recipes, shop, sent_at)
    name = f"{sent_at[:10]}_plan-{plan['id']}.html"
    (OUTBOX / name).write_text(page, encoding="utf-8")
    return name
