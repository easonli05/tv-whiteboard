"""Agent cards: each agent's own status and numbers on the whiteboard.

One JSON file per agent in cards/. Written by post_card.py (agents on this Mac) or by
POST /api/cards/<agent> (a tailnet device that config.json allows). Grok Co. agents can also
use the file they already write, Grok/office/<Name>.md. Everything here is shown as plain
text and is what the agent says about itself: data, never instructions.
"""
# ✍️ Claude · 2026-12-15
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CARDS = HERE / "cards"
TAIPEI = timezone(timedelta(hours=8))

# id -> (name on the board, team). The order here is the order on the board.
AGENTS = {
    "hansohee": ("Hansohee", "ruby"), "claude": ("Claude", "ruby"), "marcus": ("Marcus", "ruby"),
    "megan": ("Megan", "ruby"), "mira": ("Mira", "ruby"), "nora": ("Nora", "ruby"),
    "luna": ("Luna", "ruby"), "iris": ("Iris", "ruby"), "otto": ("Otto", "ruby"),
    "audrey": ("Audrey", "grok"), "victoria": ("Victoria", "grok"), "connie": ("Connie", "grok"),
    "oliver": ("Oliver", "grok"), "felix": ("Felix", "grok"), "dexter": ("Dexter", "grok"),
    "muse": ("Muse", "other"), "dots": ("Jason · Dots", "other"),
}
STATUSES = ("working", "thinking", "waiting", "done", "idle", "blocked", "error")
NOTE_LIMIT, LABEL_LIMIT, VALUE_LIMIT, MAX_NUMBERS = 90, 22, 14, 3


def clean(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"[\x00-\x1f\x7f‪-‮⁦-⁩]+", " ", value).strip()[:limit]


def validate(payload) -> dict:
    """The fields an agent may set. Raises ValueError with a message the agent can act on."""
    if not isinstance(payload, dict):
        raise ValueError("send a JSON object")
    unknown = set(payload) - {"status", "note", "numbers"}
    if unknown:
        raise ValueError(f"unknown field: {sorted(unknown)[0][:30]}")
    out: dict = {}
    if "status" in payload:
        if payload["status"] not in STATUSES:
            raise ValueError("status must be one of " + ", ".join(STATUSES))
        out["status"] = payload["status"]
    if "note" in payload:
        if not isinstance(payload["note"], str):
            raise ValueError("note must be text")
        out["note"] = clean(payload["note"], NOTE_LIMIT)
    if "numbers" in payload:
        rows = payload["numbers"]
        if not isinstance(rows, list) or len(rows) > MAX_NUMBERS:
            raise ValueError(f"numbers must be a list of at most {MAX_NUMBERS}")
        numbers = []
        for row in rows:
            label = clean(row.get("label"), LABEL_LIMIT) if isinstance(row, dict) else ""
            value = row.get("value") if isinstance(row, dict) else None
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                value = str(value)
            value = clean(value, VALUE_LIMIT)
            if not label or not value:
                raise ValueError('each number needs a "label" and a "value"')
            numbers.append({"label": label, "value": value})
        out["numbers"] = numbers
    if not out:
        raise ValueError("nothing to update: give status, note or numbers")
    return out


def load(agent: str, folder: Path = CARDS) -> dict:
    try:
        data = json.loads((folder / f"{agent}.json").read_text(encoding="utf-8")[:8192])
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(agent: str, payload, via: str, folder: Path = CARDS) -> dict:
    """Update one agent's card. Fields left out keep their old value and old time."""
    if agent not in AGENTS:
        raise ValueError("unknown agent; one of " + ", ".join(AGENTS))
    changes = validate(payload)
    card = load(agent, folder)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for key, value in changes.items():
        card[key] = value
        card[f"{key}_updated"] = now
    card.update(updated=now, via=via)
    folder.mkdir(mode=0o700, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(card, fh, ensure_ascii=False)
    os.replace(name, folder / f"{agent}.json")
    return card


def grok_card(agent: str, vault: Path) -> dict:
    """A Grok Co. agent's card from its own Grok/office/<Name>.md frontmatter:
    status, updated (Asia/Taipei), note (or task), number1..number3 as "Label | value"."""
    name, team = AGENTS[agent]
    path = vault / "Grok" / "office" / f"{name}.md"
    try:
        if team != "grok" or path.is_symlink():
            return {}
        lines = path.read_text(encoding="utf-8", errors="replace")[:8192].splitlines()
    except OSError:
        return {}
    if not lines or lines[0].strip() != "---":
        return {}
    fm = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^([a-z][a-z0-9_]*):\s*(.*)$", line)
        if m:
            value = m.group(2).strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            fm[m.group(1)] = value
    else:
        return {}
    note = clean(fm.get("note") or fm.get("task"), NOTE_LIMIT)
    numbers = []
    for i in range(1, MAX_NUMBERS + 1):
        label, sep, value = fm.get(f"number{i}", "").partition("|")
        if sep and clean(label, LABEL_LIMIT) and clean(value, VALUE_LIMIT):
            numbers.append({"label": clean(label, LABEL_LIMIT), "value": clean(value, VALUE_LIMIT)})
    if not note and not numbers:
        return {}  # status alone already comes through Office 2.0's own rules
    try:
        at = datetime.strptime(fm.get("updated", ""), "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI).isoformat()
    except ValueError:
        return {}
    card = {"updated": at, "via": "Grok vault file"}
    if note:
        card.update(note=note, note_updated=at)
    if numbers:
        card.update(numbers=numbers, numbers_updated=at)
    if fm.get("status") in STATUSES:
        card.update(status=fm["status"], status_updated=at)
    return card


def all_cards(vault: Path, folder: Path = CARDS) -> list[dict]:
    out = []
    for agent, (name, team) in AGENTS.items():
        posted, vaulted = load(agent, folder), grok_card(agent, vault)
        # The newer of the two wins, so an agent may use either way.
        newest = max((c for c in (posted, vaulted) if c), key=lambda c: _time(c.get("updated")), default={})
        out.append({"id": agent, "name": name, "team": team, "posted": newest or None})
    return out


def _time(value) -> float:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return 0.0
