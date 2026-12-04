import copy
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from switchyard import Engine, Store, ConfigError
from switchyard.engine import bucket
from switchyard.server import make_server


def config():
    return {
        "flags": {
            "search": {
                "variants": {"off": False, "on": True},
                "default": "off",
                "rules": [
                    {
                        "id": "paid",
                        "when": [{"attribute": "plan", "op": "eq", "value": "pro"}],
                        "variant": "on",
                    }
                ],
            }
        }
    }


class EngineTests(unittest.TestCase):
    def test_targeting_and_explanation(self):
        engine = Engine(config())
        self.assertEqual(
            engine.evaluate("search", "u", {"plan": "pro"})["reason"], "rule:paid"
        )
        self.assertFalse(engine.evaluate("search", "u", {})["value"])

    def test_input_mutation_does_not_change_snapshot(self):
        cfg = config()
        engine = Engine(cfg)
        cfg["flags"]["search"]["enabled"] = False
        self.assertTrue(engine.evaluate("search", "u", {"plan": "pro"})["value"])

    def test_disable_overrides_targeting(self):
        cfg = config()
        cfg["flags"]["search"]["enabled"] = False
        self.assertEqual(
            Engine(cfg).evaluate("search", "u", {"plan": "pro"})["reason"], "disabled"
        )

    def test_prerequisite(self):
        cfg = config()
        cfg["flags"]["new"] = {
            "variants": {"off": 0, "on": 1},
            "default": "off",
            "requires": {"search": "on"},
            "rules": [{"id": "all", "variant": "on"}],
        }
        engine = Engine(cfg)
        self.assertEqual(engine.evaluate("new", "u")["reason"], "prerequisite_failed")
        self.assertEqual(engine.evaluate("new", "u", {"plan": "pro"})["value"], 1)

    def test_cycle_rejected(self):
        cfg = config()
        cfg["flags"]["search"]["requires"] = {"search": "on"}
        with self.assertRaises(ConfigError):
            Engine(cfg)

    def test_monotonic_rollout(self):
        cfg = config()
        rule = cfg["flags"]["search"]["rules"][0]
        rule["when"] = []
        rule["rollout"] = 2000
        a = Engine(cfg)
        rule["rollout"] = 7000
        b = Engine(cfg)
        first = {str(i) for i in range(1000) if a.evaluate("search", str(i))["value"]}
        second = {str(i) for i in range(1000) if b.evaluate("search", str(i))["value"]}
        self.assertTrue(first < second)
        self.assertTrue(120 < len(first) < 280)
        self.assertEqual(bucket("x", "u"), bucket("x", "u"))

    def test_missing_attribute_does_not_match_not_in(self):
        cfg = config()
        cfg["flags"]["search"]["rules"][0]["when"] = [
            {"attribute": "region", "op": "not_in", "value": ["blocked"]}
        ]
        self.assertFalse(Engine(cfg).evaluate("search", "u")["value"])

    def test_type_strict_equality(self):
        cfg = config()
        cfg["flags"]["search"]["rules"][0]["when"] = [
            {"attribute": "age", "op": "eq", "value": 1}
        ]
        self.assertFalse(Engine(cfg).evaluate("search", "u", {"age": True})["value"])

    def test_failed_reload_keeps_last_good_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "flags.json"
            path.write_text(json.dumps(config()))
            store = Store(path)
            revision = store.snapshot().revision
            path.write_text("{broken")
            with self.assertRaises(ValueError):
                store.reload()
            self.assertEqual(store.snapshot().revision, revision)
            store.evaluate("search", "private-user", {"plan": "pro"})
            self.assertNotIn("private-user", json.dumps(store.metrics()))

    def test_http_evaluation_and_invalid_input(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "flags.json"
            path.write_text(json.dumps(config()))
            server = make_server(Store(path), port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                connection = http.client.HTTPConnection(
                    "127.0.0.1", server.server_port, timeout=3
                )
                connection.request(
                    "POST",
                    "/v1/evaluate",
                    json.dumps(
                        {
                            "flag": "search",
                            "subject": "u",
                            "attributes": {"plan": "pro"},
                        }
                    ),
                    {"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                self.assertTrue(json.loads(response.read())["value"])
                connection.request(
                    "POST", "/v1/evaluate", "{bad", {"Content-Type": "application/json"}
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 400)
                response.read()
                connection.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_disallow_public_binding(self):
        with self.assertRaises(ValueError):
            make_server(None, host="0.0.0.0")
