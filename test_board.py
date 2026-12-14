"""python3.11 -B -m unittest test_board"""
# ✍️ Claude · 2026-12-15
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import cards
import fetch
import publish
import server

CONFIG = {"calendars": [{"id": "me@example.com", "label": "Me"}], "shopify": True}


def stream(name, args, result, error=False):
    return "\n".join(json.dumps(e) for e in [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": args}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": error,
                                                  "content": [{"type": "text", "text": json.dumps(result)}]}]}}])


class Cards(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_update_keeps_what_was_left_out(self):
        cards.save("muse", {"status": "working", "numbers": [{"label": "Posts", "value": 1}]}, "t", self.dir)
        card = cards.save("muse", {"note": "hello"}, "t", self.dir)
        self.assertEqual((card["status"], card["numbers"][0]["value"], card["note"]), ("working", "1", "hello"))

    def test_bad_input_is_refused(self):
        for bad in ({}, {"status": "great"}, {"html": "x"}, {"numbers": [{"label": "a"}]},
                    {"numbers": [{"label": "a", "value": 1}] * 4}, [], {"note": 5}):
            with self.assertRaises(ValueError, msg=bad):
                cards.save("muse", bad, "t", self.dir)
        with self.assertRaises(ValueError):
            cards.save("../x", {"status": "idle"}, "t", self.dir)

    def test_grok_frontmatter(self):
        office = self.dir / "Grok" / "office"
        office.mkdir(parents=True)
        (office / "Felix.md").write_text('---\nstatus: working\nupdated: "2026-12-15 05:00"\nnumber1: Live | 3\n---\n')
        card = cards.grok_card("felix", self.dir)
        self.assertEqual(card["numbers"], [{"label": "Live", "value": "3"}])
        self.assertEqual(cards.grok_card("muse", self.dir), {})


class Fetch(unittest.TestCase):
    def test_only_the_exact_call_counts(self):
        calls = fetch.planned_calls(CONFIG, date(2026, 12, 15))
        name, args = calls[0]
        self.assertEqual((args["startTime"], args["endTime"]), ("2026-12-13T00:00:00", "2026-12-23T00:00:00"))
        ok = fetch.tool_results(stream(name, args, {"events": []}))
        self.assertIsNotNone(fetch._match(ok, name, args))
        other = fetch.tool_results(stream(name, {**args, "calendarId": "x@y"}, {"events": []}))
        self.assertIsNone(fetch._match(other, name, args))
        self.assertEqual(fetch.tool_results(stream(name, args, {"events": []}, error=True)), [])

    def test_a_later_page_is_not_the_planned_call(self):
        name, args = fetch.planned_calls(CONFIG, date(2026, 12, 15))[0]
        last_page = fetch.tool_results(stream(name, {**args, "pageToken": "n"}, {"timeZone": "a", "events": []}))
        self.assertIsNone(fetch._match(last_page, name, args))

    def test_the_guard_stops_unplanned_calls(self):
        calls = fetch.planned_calls(CONFIG, date(2026, 12, 15))
        name, args = calls[0]

        def code(tool, tool_input, plan=json.dumps(calls)):
            return subprocess.run([sys.executable, "-I", "-B", str(fetch.HERE / "guard.py")],
                                  input=json.dumps({"tool_name": tool, "tool_input": tool_input}).encode(),
                                  env={"TVB_PLAN": plan}, capture_output=True).returncode

        self.assertEqual(code(name, args), 0)
        self.assertEqual(code("ToolSearch", {"query": "x"}), 0)
        for tool, tool_input in ((name, {**args, "calendarId": "x@y"}), (name, {**args, "pageToken": "n"}),
                                 (fetch.SHOP_QUERY, {"query": "query { shop { name } }"}), ("Bash", {"command": "ls"})):
            self.assertEqual(code(tool, tool_input), 2, tool_input)
        self.assertEqual(code(name, args, plan="not json"), 2)

    def test_part_of_a_calendar_is_not_a_calendar(self):
        self.assertTrue(fetch.complete_calendar({"timeZone": "Asia/Taipei"}))
        for bad in (None, {}, {"error": "x", "timeZone": "a"}, {"timeZone": "a", "events": [], "nextPageToken": "n"}):
            self.assertFalse(fetch.complete_calendar(bad), bad)

    def test_a_run_that_used_anything_else_is_thrown_away(self):
        self.assertIsNone(fetch.unexpected_use(stream(fetch.LIST_EVENTS, {}, {})))
        self.assertEqual(fetch.unexpected_use(stream("mcp__claude_ai_Gmail__list_labels", {}, {})), "another tool ran")
        self.assertIsNone(fetch.unexpected_use(stream("mcp__claude_ai_Gmail__list_labels", {}, {}, error=True)))

    def test_store_skips_cancelled_and_test_orders(self):
        def order(**kw):
            return {"createdAt": "2026-12-14T12:00:00Z", "test": False, "cancelledAt": None,
                    "displayFulfillmentStatus": "UNFULFILLED",
                    "currentTotalPriceSet": {"shopMoney": {"amount": "10.5", "currencyCode": "USD"}}, **kw}
        data = {"data": {"orders": {"nodes": [order(), order(test=True), order(cancelledAt="x")]},
                         "activeProducts": {"count": 3}, "toShip": {"count": 2, "precision": "EXACT"}}}
        out = fetch.store_numbers(data, datetime(2026, 12, 14, 20, tzinfo=timezone.utc))
        self.assertEqual((out["spans"]["today"], out["to_ship"]), ({"orders": 1, "sales": 10.5}, "2"))
        self.assertIsNone(fetch.store_numbers({"errors": []}, datetime.now(timezone.utc)))


class Publish(unittest.TestCase):
    BOARD = {"now": "2026-12-15T00:00:00+00:00",
             "connectors": {"store": {"fetched": "x", "spans": {}, "to_ship": "0", "active_products": 3, "currency": "USD"},
                            "calendar": {"fetched": "x", "events": [{"title": "Flight", "start": "a", "end": "b", "all_day": False}]}},
             "todos": {"items": [{"title": "Laundry", "deadline": None, "source": "self"},
                                 {"title": "Mom's client", "deadline": None, "source": "mom_form"}]}, "office": {"asks": [{"question": "secret plan"}]},
             "cards": [{"id": "muse", "name": "Muse", "team": "other",
                        "posted": {"updated": "x", "note": "private words", "numbers": [
                            {"label": "Posts", "value": "1"}, {"label": "Door code", "value": "123456"},
                            {"label": "Orders", "value": "call Bob"}]}}]}

    def test_only_chosen_panels_leave(self):
        text = json.dumps(publish.export(self.BOARD, {"muse": "idle"}, ["store", "agents"]))
        for private in ("Flight", "Laundry", "secret plan", "private words"):
            self.assertNotIn(private, text)
        self.assertNotIn('"Posts"', text)  # no number is public until approved

    def test_only_approved_numeric_metrics(self):
        text = json.dumps(publish.export(self.BOARD, {}, ["agents"], {"muse": ["Posts", "Orders"]}))
        self.assertIn('"Posts"', text)
        for private in ("Door code", "123456", "call Bob"):
            self.assertNotIn(private, text)

    def test_calendar_and_own_tasks_when_chosen(self):
        text = json.dumps(publish.export(self.BOARD, {}, ["calendar", "tasks"]))
        self.assertIn("Flight", text)
        self.assertIn("Laundry", text)
        self.assertNotIn("Mom's client", text)

    def test_private_looking_data_is_not_published(self):
        for bad in ("a@b.co", "/Users/x", "mini.tail1.ts.net", "100.100.1.2", "ghp_abc"):
            with self.assertRaises(ValueError, msg=bad):
                publish.build(Path(tempfile.mkdtemp()), {"x": bad})


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        real = cards.save
        cls.patches = [
            mock.patch.object(cards, "save", lambda a, p, via: real(a, p, via, cls.dir)),
            mock.patch.object(server, "config", lambda: {"posters": {"100.64.0.9": ["muse"]}})]
        for p in cls.patches:
            p.start()
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        for p in cls.patches:
            p.stop()

    def call(self, path, body=None, **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{self.http.server_address[1]}{path}",
                                     data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status
        except urllib.error.HTTPError as e:
            return e.code

    def post(self, agent, **headers):
        return self.call(f"/api/cards/{agent}", {"status": "idle"}, **{"Content-Type": "application/json", **headers})

    def test_who_may_post(self):
        self.assertEqual(self.post("muse"), 403)  # no device address: local agents use post_card.py
        self.assertEqual(self.post("muse", **{"X-Forwarded-For": "100.64.0.9"}), 200)  # allowed device
        self.assertEqual(self.post("dots", **{"X-Forwarded-For": "100.64.0.9"}), 403)  # not its card
        self.assertEqual(self.post("muse", **{"X-Forwarded-For": "100.64.0.8"}), 403)  # unlisted device
        self.assertEqual(self.post("muse", Origin="https://evil.example"), 403)
        self.assertEqual(self.post("muse", Host="evil.example"), 403)

    def test_only_listed_files(self):
        for path in ("/../config.json", "/config.json", "/server.py", "/cards/muse.json", "/%2e%2e/config.json"):
            self.assertEqual(self.call(path), 404, path)
        self.assertEqual(self.call("/"), 200)
        public = Path(tempfile.mkdtemp())
        (public / "leak.html").symlink_to(Path(server.__file__))
        with mock.patch.object(server, "PUBLIC", public):
            self.assertEqual(self.call("/leak.html"), 404)


if __name__ == "__main__":
    unittest.main()
