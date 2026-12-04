# Switchyard

**Feature decisions with a reason attached.**

Switchyard is a local feature-flag engine with deterministic rollout cohorts, attribute rules, prerequisite flags, revisioned configuration snapshots, and an evaluation desk. Every decision reports the chosen variant, value, rule trace, and configuration revision.

It is a compact reference implementation for exploring rollout semantics and explaining decisions without an external control plane.

## Try the decision desk

Python 3.9+; no runtime dependencies:

```sh
python -m switchyard.server examples/features.json --port 8080
```

Open **http://127.0.0.1:8080**. Select `smart-search`, try different subject keys, and compare attributes such as `{"plan":"pro","region":"eu"}` and `{"plan":"free","region":"eu"}`. The second case fails its workspace prerequisite.

For a single CLI decision:

```sh
python -m switchyard examples/features.json smart-search demo-user-42 --attributes '{"plan":"pro","region":"eu"}'
python -m unittest discover -s tests -v
```

Optional installation: `python -m pip install .` adds `switchyard`.

## Configuration

```json
{
  "salt": "example-v1",
  "flags": {
    "new-layout": {
      "variants": {"off": false, "on": true},
      "default": "off",
      "rules": [{"id": "paid-cohort", "variant": "on", "rollout": 2500,
                 "when": [{"attribute": "plan", "op": "eq", "value": "pro"}]}]
    }
  }
}
```

`rollout` is an integer in basis points: 2500 means 25%. Conditions within a rule use AND; rules are evaluated in order and the first included match wins. Missing attributes fail conditions, including `not_in`. Supported operators: `eq`, `in`, `not_in`, `gte`, and `contains`. Equality is type-sensitive so booleans do not silently equal integers.

A flag can set `"enabled": false` to force its configured default. `"requires": {"other-flag": "variant"}` gates all its rules. Prerequisite cycles are rejected.

## Stable cohorts and reloads

SHA-256 maps the subject, flag, configuration salt, and rule ID to a bucket from 0 through 9999. Increasing a rollout threshold retains the existing cohort for that same rule and salt. Changing subject keys, salts, or rule IDs reshuffles cohorts; changing earlier rules or prerequisites can also change final decisions.

```python
from switchyard import Store

store = Store('examples/features.json')
decision = store.evaluate('smart-search', 'subject-42', {'plan': 'pro', 'region': 'eu'})
print(decision['reason'], decision['revision'])
# After an operator atomically replaces the configuration file:
revision = store.reload()
```

Reload builds and validates a candidate before swapping it under a lock. Invalid candidates leave the last good snapshot available. The HTTP demo loads its config at startup; restart it to reload. Embedded applications can call `Store.reload()` explicitly.

```mermaid
flowchart LR
    File[JSON configuration] --> Validate[Validate candidate]
    Validate --> Snapshot[Atomic snapshot swap]
    Request[Flag + subject + attributes] --> Snapshot
    Snapshot --> Prerequisites[Prerequisites + ordered rules]
    Prerequisites --> Bucket[Stable rollout bucket]
    Bucket --> Decision[Variant + trace + revision]
```

## HTTP surface

| Endpoint | Result |
| --- | --- |
| `GET /` | Local evaluation desk |
| `GET /health` | Active revision and health |
| `GET /v1/flags` | Available feature names |
| `POST /v1/evaluate` | Decision for `flag`, `subject`, and optional `attributes` |
| `GET /v1/metrics` | In-memory counts by revision, flag, and variant |

The demo binds only to loopback, caps evaluation bodies at 64 KiB, and does not retain subjects or attributes in access logs or metrics. Eleven tests cover targeting, rollouts, prerequisite cycles, configuration isolation, failed reloads, and real HTTP requests.

## Boundaries

This is an early-stage **local development service**, not a hardened public server or a hosted flag platform. It has no authentication, TLS, distributed config propagation, experiment statistics, persistent metrics, config editor, or tenant isolation. Do not expose it through a public proxy. Clients supply attributes; they are not verified identities. Flags are behavior controls, not authorization checks. Metrics reset on restart and grow with revision/flag/variant combinations. The HTTP server is a standard-library demo and is not designed for hostile or high-volume traffic.

[Design decisions](DESIGN.md) · [Contributing](CONTRIBUTING.md) · MIT
