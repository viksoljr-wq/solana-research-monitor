import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from rich.console import Console

import ai_monitor
import analysis
import market
import notifications
import storage


class MonitorTests(unittest.TestCase):
    def test_rate_limit_skips_requests_until_retry_after(self):
        with patch.dict(market._retry_at, clear=True), patch.object(
            market, "time"
        ), httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(
            429, headers={"Retry-After": "60"}
        ))) as client:
            market.time.monotonic.side_effect = [0, 0, 30, 61, 61]
            with self.assertRaises(httpx.HTTPStatusError):
                market.get_json(client, "https://example.org/one")
            with self.assertRaisesRegex(ValueError, "rate limited"):
                market.get_json(client, "https://example.org/two")
            with self.assertRaises(httpx.HTTPStatusError):
                market.get_json(client, "https://example.org/three")

    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.usage = directory / "usage.json"
        self.records = directory / "reviews.jsonl"
        self.enterContext(patch.object(storage, "USAGE_PATH", self.usage))
        self.enterContext(patch.object(storage, "DB_PATH", self.records))
        self.enterContext(patch.object(ai_monitor, "DB_PATH", self.records))
        self.enterContext(patch.object(storage, "MAX_API_CALLS_PER_DAY", 10))
        self.enterContext(patch.object(storage, "MAX_SCANS_PER_DAY", 10))
        self.console = Console(file=io.StringIO())
        self.enterContext(patch.object(ai_monitor, "console", self.console))
        self.enterContext(patch.object(notifications, "console", self.console))

    def test_final_scan_can_finish_and_partial_review_survives_model_failure(self):
        candidates = [
            dict(token_address=addr, symbol="[/untrusted]", liquidity_usd=15000, volume_24h_usd=5000)
            for addr in ("first", "second")
        ]
        result = dict(token_address="first", stance="bullish_watch", confidence=100, reasons_for=["Evidence"])
        with patch.object(storage, "MAX_SCANS_PER_DAY", 1), patch.object(
            ai_monitor, "discover_candidates", return_value=candidates
        ), patch.object(ai_monitor, "call_agent", side_effect=[[result], ValueError("bad reply")]), patch.object(
            notifications, "send_telegram", return_value=True
        ) as send:
            with self.assertRaisesRegex(ai_monitor.AnalysisFailure, "bad reply"):
                ai_monitor.run_cycle()
            self.assertFalse(ai_monitor.run_cycle())
        self.assertTrue(json.loads(self.records.read_text())["alert"])
        self.assertEqual(storage.read_usage()["api_calls"], 2)
        send.assert_called_once()

    def test_empty_and_failed_market_scans_consume_budget(self):
        with patch.object(storage, "MAX_SCANS_PER_DAY", 2), patch.object(
            ai_monitor, "discover_candidates", side_effect=[[], ValueError("unavailable")]
        ) as discover:
            self.assertTrue(ai_monitor.run_cycle())
            self.assertFalse(ai_monitor.run_cycle())
            self.assertFalse(ai_monitor.run_cycle())
        self.assertEqual(discover.call_count, 2)
        self.assertEqual(storage.read_usage()["api_calls"], 0)
        self.assertEqual(storage.read_usage()["scans"], 2)

    def test_concurrent_reservations_respect_cap_and_new_utc_day(self):
        with patch.object(storage, "MAX_API_CALLS_PER_DAY", 3), ThreadPoolExecutor(max_workers=4) as pool:
            reservations = list(pool.map(storage.reserve_usage, ["api_calls"] * 8))
        self.assertEqual(sum(ok for ok, _ in reservations), 3)
        self.assertEqual(storage.read_usage()["api_calls"], 3)
        with patch.object(storage, "utc_day", return_value="2030-01-01"):
            self.assertEqual(storage.reserve_usage("scans")[1], dict(date_utc="2030-01-01", scans=1, api_calls=0))

    def test_invalid_counters_are_preserved(self):
        for data in ("{", "[]", json.dumps(dict(date_utc=storage.utc_day(), scans=0, api_calls=True))):
            self.usage.write_text(data)
            with self.assertRaises(ValueError):
                storage.reserve_usage("scans")
            self.assertEqual(self.usage.read_text(), data)

    def test_discovery_uses_base_token_and_finite_metrics(self):
        pair = dict(chainId="solana", baseToken={"address": "A", "symbol": "ALPHA"},
                    liquidity={"usd": 150000}, volume={"h24": 50000}, priceUsd="0.25", txns=[])
        def respond(request):
            if "token-pairs" in request.url.path:
                data = [dict(pair, baseToken={"address": "B"}, liquidity={"usd": 999999}),
                        dict(pair, liquidity={"usd": "Infinity"}), pair]
            elif request.url.host == "api.rugcheck.xyz":
                return httpx.Response(503)
            else:
                data = [{"chainId": "solana", "tokenAddress": "A"}]
            return httpx.Response(200, json=data)

        with httpx.Client(transport=httpx.MockTransport(respond)) as client, patch.object(
            market, "MIN_LIQUIDITY_USD", 15000
        ), patch.object(market, "MIN_VOLUME_24H_USD", 5000):
            token, = market.discover_candidates(client)
        self.assertEqual((token["symbol"], token["price_usd"], token["liquidity_usd"]), ("ALPHA", 0.25, 150000))
        self.assertIsNone(token["transactions_24h"])
        self.assertEqual(token["safety_status"], "UNKNOWN")

    def test_model_response_schema_and_address_binding(self):
        row = dict(candidate_id="C1", summary="Mixed signals", stance="neutral", confidence=63,
                   reasons_for=[], reasons_against=[], risk_flags=[], missing_checks=[])
        provider = {"model": "test", "role": "review"}
        for rows, valid in (([row], True), ([], False), ([row, row], False),
                            ([dict(row, token_address="other")], False), ([dict(row, stance=[])], False)):
            reply = {"message": {"content": json.dumps({"results": rows})}}
            with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=reply))) as client:
                if valid:
                    result, = analysis.call_agent(client, provider, [{"token_address": "A"}])
                    self.assertEqual(result["token_address"], "A")
                else:
                    with self.assertRaises(ValueError):
                        analysis.call_agent(client, provider, [{"token_address": "A"}])

    def test_telegram_handles_long_messages_and_keeps_token_out_of_errors(self):
        message = "a" * 4000 + "\n" + "[/metadata]" * 500
        token = "123456:example"
        with patch.dict(os.environ, TELEGRAM_BOT_TOKEN=token, TELEGRAM_CHAT_ID="1"), patch.object(
            notifications.httpx, "post", return_value=Mock()
        ) as post:
            self.assertTrue(notifications.send_telegram(message))
            chunks = [call.kwargs["json"]["text"] for call in post.call_args_list]
            self.assertTrue(all(len(chunk) <= 4096 for chunk in chunks))
            self.assertEqual("".join(chunks), message)
            post.side_effect = httpx.ConnectError(f"Failed request with {token}")
            notifications.deliver_alerts(["[/metadata]"])
        self.assertNotIn(token, self.console.file.getvalue())
        self.assertIn("Telegram send failed", self.console.file.getvalue())


if __name__ == "__main__":
    unittest.main()
