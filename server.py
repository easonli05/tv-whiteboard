"""The TV whiteboard server. Binds to 127.0.0.1; the tailnet reaches it through `tailscale serve`.

Reads (never writes) Office 2.0's status feed and model.js, the One Thing database, Focus.md,
Grok/office notes and its own connector cache. Its one write is an agent's card, and only from a
tailnet device that config.json lists under "posters" for that card. Agents on this Mac use
post_card.py instead, so a plain local request can post nothing.
"""
# ✍️ Claude · 2026-12-15
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cards
import fetch

HERE = Path(__file__).resolve().parent
PUBLIC = HERE / "public"
VAULT = Path.home() / "Documents" / "Ruby"
OFFICE_URL = "http://127.0.0.1:4646/api/status"
# public/office-model.js is a copy of Office 2.0's status rules; the board says so when the original changes.
OFFICE_MODEL = Path.home() / "Projects" / "office2" / "public" / "model.js"
TODO_DB = Path.home() / "Services" / "one-task" / "shared" / "data" / "one-task.sqlite"
HOSTS = {"127.0.0.1", "localhost"}
FRESH, RETRY, BODY_LIMIT = 1800, 600, 2048
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/manifest+json", ".png": "image/png"}

_refresh = {"running": False, "last": 0.0}
_lock = threading.Lock()
_posts: list[float] = []


def config() -> dict:
    return json.loads((HERE / "config.json").read_text(encoding="utf-8"))


def refresh_if_stale(cache: dict) -> None:
    """Only while someone is looking at the board: at most one connector run per half hour
    (per 10 minutes after a failure). No screen on, no runs."""
    if not config().get("auto_refresh"):
        return
    now = time.time()
    ages = [_age(cache.get(k, {}).get("fetched"), now) for k in ("calendar", "store")]
    if max(ages) < FRESH:
        return
    with _lock:
        if _refresh["running"] or now - _refresh["last"] < RETRY:
            return
        _refresh.update(running=True, last=now)

    def work():
        try:
            out = fetch.refresh(config())
            print(f"fetch calendar={out.get('calendar_error', 'ok')} store={out.get('store_error', 'ok')}", flush=True)
        except Exception as e:  # noqa: BLE001: the board keeps serving the last good data
            print(f"fetch failed: {type(e).__name__}", flush=True)
        finally:
            _refresh["running"] = False

    threading.Thread(target=work, daemon=True).start()


def _age(stamp, now: float) -> float:
    try:
        return now - datetime.fromisoformat(stamp).timestamp()
    except (TypeError, ValueError):
        return float("inf")


def office() -> dict:
    try:
        with urllib.request.urlopen(OFFICE_URL, timeout=4) as res:
            d = json.load(res)
        return {"ruby": d["ruby"], "grok": d["grok"], "decisions_open": d["decisions_open"],
                "asks": [{"question": x["question"], "from": x["from"]} for x in d["decisions"] if x["status"] == "open"][:4],
                "queue": {"open": d["board"]["counts"]["todo"] + d["board"]["counts"]["doing"],
                          "doing": d["board"]["doing"][:3]}}
    except Exception as e:  # noqa: BLE001
        return {"error": f"Office 2.0 didn't answer ({type(e).__name__})"}


def office_rules_changed() -> bool:
    try:
        return OFFICE_MODEL.read_bytes() != (PUBLIC / "office-model.js").read_bytes()
    except OSError:
        return False


def todos() -> dict:
    """Active tasks in the One Thing app, opened read-only."""
    try:
        db = sqlite3.connect(f"file:{TODO_DB}?mode=ro", uri=True, timeout=2)
        try:
            rows = db.execute("select title, deadline_at, deadline_was_defaulted, snoozed_until, source from tasks "
                              "where status='active' order by deadline_at").fetchall()
        finally:
            db.close()
    except sqlite3.Error as e:
        return {"error": f"Couldn't read the to-do app ({type(e).__name__})"}
    return {"items": [{"title": t[:100], "deadline": None if defaulted else due, "snoozed_until": snooze,
                       "source": source} for t, due, defaulted, snooze, source in rows]}


def focus_steps() -> list[str]:
    try:
        text = (VAULT / "Focus" / "Focus.md").read_text(encoding="utf-8")
    except OSError:
        return []
    part = text.partition("## Main project")[2].partition("\n## ")[0]
    steps = re.findall(r"^\s*- \[ \] (.+)$", part, re.M)
    return [s[:100] for s in steps if not re.match(r"step (one|two|three)\b", s)][:2]


def board() -> dict:
    cache = fetch.load_cache()
    refresh_if_stale(cache)
    version = max(int(p.stat().st_mtime) for p in PUBLIC.iterdir())
    return {"now": datetime.now(timezone.utc).isoformat(), "version": version, "office": office(),
            "cards": cards.all_cards(VAULT), "todos": todos(), "focus": focus_steps(),
            "connectors": cache, "fetching": _refresh["running"], "office_rules_changed": office_rules_changed()}


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").rsplit(":", 1)[0].lower() in HOSTS

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; form-action 'none'; "
                                                    "object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, data: dict) -> None:
        self._send(code, json.dumps(data).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"error": "Unknown host"})
        route = self.path.split("?", 1)[0]
        if route == "/api/board":
            return self._json(200, board())
        # Only the files that exist in public/, by exact name, never a link.
        name = "index.html" if route == "/" else route.lstrip("/")
        path = next((p for p in PUBLIC.iterdir() if p.name == name), None)
        if not path or path.is_symlink() or not path.is_file() or path.resolve().parent != PUBLIC.resolve():
            return self._json(404, {"error": "Not found"})
        self._send(200, path.read_bytes(), TYPES.get(path.suffix, "application/octet-stream"))

    do_HEAD = do_GET

    def do_POST(self):
        m = re.fullmatch(r"/api/cards/([a-z]{1,12})", self.path)
        # `tailscale serve` adds X-Forwarded-For with the calling device's address. No address, no posting.
        source = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
        code, data = self._post(m.group(1) if m else None, source)
        print(f"post {m.group(1) if m else '-'} from={source[:45] or 'no-device'} code={int(code)}", flush=True)
        self._json(code, data)

    def _post(self, agent, source):
        if not self._host_ok() or self.headers.get("Origin"):  # agents aren't web pages
            return HTTPStatus.FORBIDDEN, {"error": "Not allowed"}
        if agent not in cards.AGENTS:
            return 404, {"error": "No such card"}
        if agent not in config().get("posters", {}).get(source, []):
            return 403, {"error": "This device isn't allowed to post that card. Ask the owner to add it."}
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return 415, {"error": "Content-Type must be application/json"}
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            length = -1
        if not 0 < length <= BODY_LIMIT:
            return 413, {"error": "Body must be 1 to 2048 bytes"}
        now = time.monotonic()
        with _lock:
            _posts[:] = [t for t in _posts if now - t < 60]
            if len(_posts) >= 120:
                return 429, {"error": "Too many posts, wait a minute"}
            _posts.append(now)
            try:
                payload = json.loads(self.rfile.read(length))
                card = cards.save(agent, payload, "tailnet")
            except (ValueError, UnicodeDecodeError) as e:
                return 400, {"error": str(e)[:120]}
        return 200, {"card": card}

    def log_message(self, fmt, *args):
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=4848)
    ap.add_argument("--allow-host", action="append", default=[])
    args = ap.parse_args()
    HOSTS.update(h.lower() for h in args.allow_host)
    print(f"TV whiteboard on http://127.0.0.1:{args.port}/", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
