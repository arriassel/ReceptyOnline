"""Shared test helpers: an isolated state dir (DB, decisions.md, outbox) and tiny .docx files."""
import shutil
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from receptyapp import db, decisions, emailer  # noqa: E402


class IsolatedTestCase(unittest.TestCase):
    """Points the app's DB / decisions.md / outbox into a temp dir for each test."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="receptyapp-test-"))
        self._saved = (db.DB_PATH, decisions.DECISIONS_FILE, emailer.OUTBOX)
        db.DB_PATH = self.tmp / "test.db"
        decisions.DECISIONS_FILE = self.tmp / "decisions.md"
        emailer.OUTBOX = self.tmp / "outbox"
        self.conn = db.connect()

    def tearDown(self):
        self.conn.close()
        db.DB_PATH, decisions.DECISIONS_FILE, emailer.OUTBOX = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)


def add_recipe(conn, title, category="Hlavní jídla", source="mine", difficulty="easy", status="ok",
               subcategory="", ingredients=None, steps=None, active=1, missing=0):
    """Insert a synthetic recipe and return its id."""
    import json
    cur = conn.execute(
        "INSERT INTO recipes(key, source, title, category, subcategory, status, ingredients, steps, "
        "difficulty, active, missing, imported_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (f"test:{source}:{title}", source, title, category, subcategory, status,
         json.dumps(ingredients or ["1 cibule", "200 g sýra"], ensure_ascii=False),
         json.dumps(steps or ["Uvařit."], ensure_ascii=False),
         difficulty, active, missing, datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return cur.lastrowid


def make_docx(path, paragraphs):
    """Write a minimal .docx whose body has one paragraph per item ('\\n' inside = line break)."""
    body = ""
    for p in paragraphs:
        runs = "<w:br/>".join(f"<w:t xml:space=\"preserve\">{escape(part)}</w:t>" for part in p.split("\n"))
        body += f"<w:p><w:r>{runs}</w:r></w:p>"
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}</w:body></w:document>")
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", doc)
    return path
