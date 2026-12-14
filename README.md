# ReceptyApp

Local lunch planner built on the `recepty/` folder. It offers options for each meal, builds a shopping list, "sends" the plan (an HTML email in `outbox/` for now), remembers what was sent and chosen, and lets you vote.

- **Start:** double-click `start.bat` (or run `python app.py`), which opens http://localhost:8765.
- **Tests:** `run_tests.bat` (or `python -m unittest discover -s tests`). They use a temporary database, so your real data is never touched.
- **Needs:** Python 3.10+ only. No packages to install.

## Two versions, same UI

| | Light: `index.html` | Server: `start.bat` |
|---|---|---|
| What it is | One file (about 250 KB) with the UI, the recipes and all the logic inside | Python on this PC, page at localhost |
| Works | Anywhere with a browser: double-click, mail attachment, GitHub Pages | Only on this PC, while the window is open |
| Votes and history | In that browser only. Nastavení → Záloha moves them to another device | `data/receptyapp.db` + `data/decisions.md` |
| New recipes | Run `build_web.bat` again, then replace the file | **Rescan** button |

The light version holds lunch recipes only. `python build_web.py --all` includes everything. The two versions do not share votes or history.

**Online:** https://arriassel.github.io/ReceptyOnline/ is served by GitHub Pages from `index.html` on branch `main`. To change it: rebuild (`build_web.bat`), commit, push; the page updates a minute or two later. The repository is public. `.gitignore` keeps the original recipes, votes, history and `plan.md` on this PC.

## Files

| Path | What |
|---|---|
| `recepty/` | Your recipes (read-only input). **Rescan** in Knihovna picks up changes. |
| `data/easy_recipes.json` | Common easy recipes and lunch recipes from *Kuchařka pro dceru* (source "běžný recept"). Editable. |
| `data/ideas.json` | New ideas you have never cooked, picked to fit your style. Each has a `Proč:` note. Editable. |
| `data/receptyapp.db` | State: votes, plans, history (SQLite). Created on first start. |
| `data/decisions.md` | Generated log of what was chosen, passed over and voted, plus a taste summary. Claude reads it before proposing new ideas. |
| `outbox/` | One HTML email per sent plan. |
| `index.html` | The light version. Generated, do not edit by hand. |
| `plan.md` | Open questions, decisions, picking rules. |

`RECEPTYAPP_STATE=<dir>` puts the DB, decisions.md and outbox somewhere else (for trying things out). `RECEPTYAPP_PORT` changes the port.

## Code

- `app.py`: the web server and JSON API
- `receptyapp/importer.py`: reads `.docx` recipes, assigns category, status and difficulty
- `receptyapp/planner.py`: picking rules, plans, sending, history
- `receptyapp/shopping.py`: merged shopping list
- `receptyapp/emailer.py`: the email HTML
- `receptyapp/decisions.py`: `decisions.md`
- `static/`: the UI (Czech, plain JS); `static/local.js` is the in-page engine of the light version. **The picking rules exist twice** (`planner.py` and `local.js`), so change both
- `build_web.py`: builds `index.html`; shopping word lists and default settings are taken from the Python code
- `tests/`: unittest suite; `test_web.py` runs the page code in Node (the one inside VS Code is enough) and compares it with Python
