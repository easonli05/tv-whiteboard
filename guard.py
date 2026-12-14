"""PreToolUse hook for the fetch run: a tool call that isn't exactly one of the planned ones
is stopped before it runs. Anything odd, including an error here, stops the call."""
# ✍️ Claude · 2026-12-15
import json
import os
import sys

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import fetch

    event = json.load(sys.stdin)
    if fetch.allowed(event["tool_name"], event.get("tool_input") or {}, json.loads(os.environ["TVB_PLAN"])):
        sys.exit(0)
except SystemExit:
    raise
except BaseException:  # fail closed: only exit code 2 blocks a call
    pass
print("Not one of the planned calls.", file=sys.stderr)
sys.exit(2)
