"""ReceptyApp – local recipe planner.  Run:  python app.py   (then open http://localhost:8765)"""
import json
import mimetypes
import os
import re
import sys
import threading
import traceback
import urllib.parse
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from receptyapp import db, decisions, emailer, importer, planner

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
PORT = int(os.environ.get("RECEPTYAPP_PORT", 8765))
LOCK = threading.Lock()  # one user, keep it simple: one request touches the DB at a time


def next_send(schedule):
    if not schedule.get("enabled") or not schedule.get("weekdays"):
        return None
    hh, mm = (int(x) for x in schedule.get("time", "17:00").split(":"))
    now = datetime.now()
    for d in range(8):
        t = (now + timedelta(days=d)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if t.weekday() in schedule["weekdays"] and t > now:
            return t.isoformat(timespec="minutes")
    return None


def state(conn):
    recipes = db.all_recipes(conn)
    cats = {}
    for r in recipes:
        if r["missing"]:
            continue
        cats[r["category"]] = cats.get(r["category"], 0) + 1
        if r["subcategory"]:
            p = planner.category_path(r)
            cats[p] = cats.get(p, 0) + 1
    settings = db.get_settings(conn)
    return {
        "settings": settings,
        "categories": [{"path": k, "count": v} for k, v in sorted(cats.items())],
        "counts": {
            "total": sum(1 for r in recipes if not r["missing"]),
            "mine": sum(1 for r in recipes if r["source"] == "mine" and not r["missing"]),
            "added": sum(1 for r in recipes if r["source"] == "added"),
            "idea": sum(1 for r in recipes if r["source"] == "idea"),
            "never_sent": sum(1 for r in recipes if not r["last_sent"] and not r["missing"]),
        },
        "next_send": next_send(settings["schedule"]),
    }


def vote(conn, rid, value):
    if value == 0:  # undo the last vote
        conn.execute("DELETE FROM votes WHERE id = (SELECT MAX(id) FROM votes WHERE recipe_id = ?)", (rid,))
    else:
        conn.execute("INSERT INTO votes(recipe_id, value, created) VALUES(?, ?, ?)",
                     (rid, 1 if value > 0 else -1, planner.now_iso()))
    conn.commit()
    decisions.write(conn)
    return db.get_recipe(conn, rid)


def update_recipe(conn, rid, body):
    if "active" in body:
        conn.execute("UPDATE recipes SET active = ? WHERE id = ?", (1 if body["active"] else 0, rid))
    if "difficulty_override" in body:
        val = body["difficulty_override"] or None
        if val not in (None, "easy", "medium", "complex"):
            raise ValueError("bad difficulty")
        conn.execute("UPDATE recipes SET difficulty_override = ? WHERE id = ?", (val, rid))
    conn.commit()
    return db.get_recipe(conn, rid)


def send_plan(conn, pid):
    result = planner.send(conn, pid)
    decisions.write(conn)
    return result


# (method, regex, handler(conn, match, body))
ROUTES = [
    ("GET", r"/api/state", lambda c, m, b: state(c)),
    ("GET", r"/api/recipes", lambda c, m, b: db.all_recipes(c)),
    ("GET", r"/api/recipes/(\d+)", lambda c, m, b: db.get_recipe(c, int(m[1]))),
    ("POST", r"/api/recipes/(\d+)/vote", lambda c, m, b: vote(c, int(m[1]), int(b.get("value", 0)))),
    ("POST", r"/api/recipes/(\d+)", lambda c, m, b: update_recipe(c, int(m[1]), b)),
    ("POST", r"/api/rescan", lambda c, m, b: importer.rescan(c)),
    ("POST", r"/api/settings", lambda c, m, b: db.save_settings(c, b)),
    ("GET", r"/api/plan", lambda c, m, b: planner.current_draft(c)),
    ("POST", r"/api/plan/generate", lambda c, m, b: planner.generate(c)),
    ("POST", r"/api/plan/(\d+)/reroll", lambda c, m, b: planner.reroll(c, int(m[1]), int(b["slot"]))),
    ("POST", r"/api/plan/(\d+)/choose", lambda c, m, b: planner.choose(c, int(m[1]), int(b["slot"]), int(b["recipe_id"]))),
    ("POST", r"/api/plan/(\d+)/add_slot", lambda c, m, b: planner.add_slot(c, int(m[1]), b["slot"])),
    ("POST", r"/api/plan/(\d+)/remove_slot", lambda c, m, b: planner.remove_slot(c, int(m[1]), int(b["slot"]))),
    ("POST", r"/api/plan/(\d+)/send", lambda c, m, b: send_plan(c, int(m[1]))),
    ("GET", r"/api/history", lambda c, m, b: planner.history(c)),
    ("GET", r"/api/decisions", lambda c, m, b: {"markdown": decisions.build(c)}),
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # quiet console

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, base, rel):
        target = (base / rel).resolve()
        if base.resolve() not in target.parents or not target.is_file():
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def _api(self, method):
        path = urllib.parse.urlparse(self.path).path
        body = {}
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        for meth, rx, fn in ROUTES:
            m = re.fullmatch(rx, path)
            if meth == method and m:
                try:
                    with LOCK:
                        conn = db.connect()
                        try:
                            return self._send(200, fn(conn, m, body))
                        finally:
                            conn.close()
                except (ValueError, KeyError, IndexError, TypeError) as e:
                    return self._send(400, {"error": str(e.args[0]) if e.args else type(e).__name__})
                except Exception as e:
                    traceback.print_exc()
                    return self._send(500, {"error": str(e)})
        self._send(404, {"error": "unknown endpoint"})

    def do_GET(self):
        path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        if path.startswith("/api/"):
            return self._api("GET")
        if path in ("/", "/index.html"):
            return self._file(STATIC, "index.html")
        if path.startswith("/static/"):
            return self._file(STATIC, path[len("/static/"):])
        if path.startswith("/outbox/"):
            return self._file(emailer.OUTBOX, path[len("/outbox/"):])
        self._send(404, {"error": "not found"})

    def do_POST(self):
        self._api("POST")


def main():
    conn = db.connect()
    if conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0] == 0:
        print("First run – importing recipes …")
        print(importer.rescan(conn))
    decisions.write(conn)
    conn.close()
    url = f"http://localhost:{PORT}"
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"ReceptyApp running at {url}  (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
