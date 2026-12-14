#!/usr/bin/env python3.11
"""Post or update your own card on the TV whiteboard (agents on this Mac).

  python3.11 post_card.py hansohee --status working --note "Weekly plan" --num "Open asks=2"

Only give what changed. --num (up to 3) replaces all your numbers.
"""
# ✍️ Claude · 2026-12-15
import argparse
import sys

import cards


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("agent", choices=list(cards.AGENTS))
    ap.add_argument("--status", choices=list(cards.STATUSES))
    ap.add_argument("--note")
    ap.add_argument("--num", action="append", metavar="LABEL=VALUE")
    ap.add_argument("--no-numbers", action="store_true", help="remove your numbers")
    args = ap.parse_args()
    payload: dict = {}
    if args.status:
        payload["status"] = args.status
    if args.note is not None:
        payload["note"] = args.note
    if args.num:
        payload["numbers"] = [dict(zip(("label", "value"), n.partition("=")[::2])) for n in args.num]
    if args.no_numbers:
        payload["numbers"] = []
    try:
        cards.save(args.agent, payload, "this Mac")
    except ValueError as e:
        print(f"Not posted: {e}", file=sys.stderr)
        return 1
    print(f"Posted {args.agent}'s card.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
