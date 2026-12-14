"""Publish a public, read-only copy of the board to GitHub Pages (branch gh-pages).

Only the panels named in config.json "public_panels" leave this Mac, field by field from an
allow list. The branch is one commit, replaced each time.

  python3.11 publish.py --dry-run DIR   build the site into DIR, push nothing
  python3.11 publish.py                 build and push, if config.json "publish" is true
"""
# ✍️ Claude · 2026-12-15
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARD = "http://127.0.0.1:4848/api/board"
NODE, GIT, GH = "/opt/homebrew/bin/node", "/opt/homebrew/bin/git", "/opt/homebrew/bin/gh"
PANELS = {"week": "calendar", "tasks": "tasks", "snifari": "store", "agents": "agents"}  # section id -> panel name
# An agent's number goes public only if config.json "public_numbers" names that agent and label,
# and only if the value is a plain number (with an optional currency sign or percent).
NUMERIC = re.compile(r"-?(A\$|US\$|\$)?\d{1,3}(,?\d{3}){0,3}(\.\d{1,2})?%?")
STORE_FIELDS = ("fetched", "spans", "to_ship", "active_products", "currency", "partial")
# Nothing that looks like an address, a local path, the tailnet or a secret may go out.
FORBIDDEN = re.compile(r"@[A-Za-z0-9-]+\.[A-Za-z]|/Users/|\.ts\.net|\b100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d|"
                       r"\b(sk-|ghp_|gho_|github_pat_|xox[bap]-|shpat_|AIza)|BEGIN [A-Z ]*PRIVATE KEY")


def export(board: dict, statuses: dict, panels: list[str], approved: dict | None = None) -> dict:
    out: dict = {"public": True, "now": board["now"], "version": 1, "fetching": False, "office": {},
                 "hidden": [section for section, panel in PANELS.items() if panel not in panels and section != "agents"],
                 "statuses": {}, "cards": [], "connectors": {}, "todos": {"items": []}, "focus": []}
    cache = board.get("connectors") or {}
    if "store" in panels and cache.get("store"):
        out["connectors"]["store"] = {k: cache["store"].get(k) for k in STORE_FIELDS}
    if "calendar" in panels and cache.get("calendar"):
        out["connectors"]["calendar"] = {"fetched": cache["calendar"]["fetched"], "events": [
            {k: e[k] for k in ("title", "start", "end", "all_day")} for e in cache["calendar"]["events"]]}
    if "tasks" in panels:
        now = datetime.fromisoformat(board["now"])
        # Only his own tasks: ones that came in through his mom's form are her words, not for publishing.
        out["todos"] = {"items": [{"title": t["title"], "deadline": t["deadline"]}
                                  for t in board.get("todos", {}).get("items", [])
                                  if t.get("source") == "self" and not (
                                      t.get("snoozed_until") and datetime.fromisoformat(
                                          t["snoozed_until"].replace("Z", "+00:00")) > now)]}
        out["focus"] = list(board.get("focus") or [])
    if "agents" in panels:
        out["statuses"] = statuses
        for card in board["cards"]:
            posted = card.get("posted") or {}
            # Never the note, and never a number nobody approved: both are free text.
            allowed = (approved or {}).get(card["id"], [])
            numbers = [{"label": n["label"], "value": n["value"]} for n in posted.get("numbers") or []
                       if n["label"] in allowed and NUMERIC.fullmatch(n["value"])]
            public = {"updated": posted.get("numbers_updated") or posted["updated"], "numbers": numbers} if numbers else None
            out["cards"].append({"id": card["id"], "name": card["name"], "team": card["team"], "posted": public})
    return out


def build(site: Path, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False)
    found = FORBIDDEN.search(text)
    if found:
        raise ValueError("not publishing: the data holds something that looks private")
    site.mkdir(parents=True, exist_ok=True)
    page = (HERE / "public" / "index.html").read_text(encoding="utf-8")
    page = page.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<meta name="board-source" content="data.json">\n'
                        '<meta name="robots" content="noindex, nofollow">')
    page = page.replace('<link rel="manifest" href="manifest.json">\n', "")
    (site / "index.html").write_text(page, encoding="utf-8")
    for name in ("board.css", "board.js", "status.js"):
        shutil.copyfile(HERE / "public" / name, site / name)
    (site / "data.json").write_text(text, encoding="utf-8")
    (site / ".nojekyll").write_text("")


def current_board() -> dict:
    for _ in range(18):  # asking also starts a connector refresh if one is due; give it time
        with urllib.request.urlopen(BOARD, timeout=20) as res:
            board = json.load(res)
        if not board.get("fetching"):
            break
        time.sleep(10)
    return board


def push(site: Path, config: dict) -> None:
    def git(*args):
        subprocess.run([GIT, "-C", str(site), "-c", f"user.name={config['git_name']}", "-c",
                        f"user.email={config['git_email']}", "-c", "credential.helper=",
                        "-c", f"credential.helper=!{GH} auth git-credential", *args],
                       check=True, capture_output=True, timeout=120)
    git("init", "-q", "-b", "gh-pages")
    git("add", "-A")
    git("commit", "-q", "-m", "Board snapshot")
    git("push", "-q", "--force", f"https://github.com/{config['repo']}.git", "gh-pages")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", metavar="DIR")
    args = ap.parse_args()
    config = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    if not args.dry_run and not config.get("publish"):
        print("publish is off in config.json")
        return 0
    board = current_board()
    done = subprocess.run([NODE, str(HERE / "statuses.mjs")], input=json.dumps(board).encode(),
                          capture_output=True, check=True, timeout=30)
    data = export(board, json.loads(done.stdout), config.get("public_panels", []), config.get("public_numbers"))
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if args.dry_run:
        build(Path(args.dry_run), data)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            build(Path(tmp), data)
            push(Path(tmp), config["publish_to"])
    print(f"{stamp} {'built' if args.dry_run else 'published'} panels={','.join(config.get('public_panels', []))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
