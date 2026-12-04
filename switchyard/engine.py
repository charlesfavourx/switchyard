import copy
import hashlib
import json
import threading
from collections import Counter


class ConfigError(ValueError):
    pass


OPS = {"eq", "in", "not_in", "gte", "contains"}


def bucket(flag, subject, salt=""):
    encoded = json.dumps(
        [salt, flag, subject], separators=(",", ":"), ensure_ascii=False
    )
    return int.from_bytes(hashlib.sha256(encoded.encode()).digest()[:8], "big") % 10000


class Engine:
    def __init__(self, config):
        # Copy before validation so callers cannot mutate a live configuration.
        self._config = copy.deepcopy(config)
        self._validate()
        encoded = json.dumps(
            self._config, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        self.revision = hashlib.sha256(encoded.encode()).hexdigest()[:16]

    def _validate(self):
        cfg = self._config
        if not isinstance(cfg, dict) or not isinstance(cfg.get("flags"), dict):
            raise ConfigError("configuration must contain a flags object")
        if not isinstance(cfg.get("salt", ""), str):
            raise ConfigError("salt must be a string")
        for name, flag in cfg["flags"].items():
            if not isinstance(name, str) or not name or not isinstance(flag, dict):
                raise ConfigError(
                    "flags must have nonempty string names and object definitions"
                )
            variants = flag.get("variants")
            if (
                not isinstance(variants, dict)
                or not variants
                or any(not isinstance(v, str) or not v for v in variants)
            ):
                raise ConfigError(f"{name}: variants must be a nonempty object")
            if flag.get("default") not in variants:
                raise ConfigError(f"{name}: default must name a variant")
            if type(flag.get("enabled", True)) is not bool:
                raise ConfigError(f"{name}: enabled must be boolean")
            requirements = flag.get("requires", {})
            if not isinstance(requirements, dict):
                raise ConfigError("requires must be an object")
            for dep, variant in requirements.items():
                target = cfg["flags"].get(dep)
                if not isinstance(target, dict) or variant not in target.get(
                    "variants", {}
                ):
                    raise ConfigError(f"{name}: invalid prerequisite {dep}")
            rules = flag.get("rules", [])
            if not isinstance(rules, list):
                raise ConfigError("rules must be a list")
            ids = set()
            for rule in rules:
                if not isinstance(rule, dict):
                    raise ConfigError("rules must be objects")
                ident = rule.get("id")
                if not isinstance(ident, str) or not ident or ident in ids:
                    raise ConfigError(
                        f"{name}: rule IDs must be unique nonempty strings"
                    )
                ids.add(ident)
                if rule.get("variant") not in variants:
                    raise ConfigError(f"{name}: unknown rule variant")
                rollout = rule.get("rollout", 10000)
                if type(rollout) is not int or not 0 <= rollout <= 10000:
                    raise ConfigError(
                        "rollout must be integer basis points from 0 to 10000"
                    )
                conditions = rule.get("when", [])
                if not isinstance(conditions, list):
                    raise ConfigError("when must be a list")
                for condition in conditions:
                    if (
                        not isinstance(condition, dict)
                        or condition.get("op") not in OPS
                        or not isinstance(condition.get("attribute"), str)
                        or "value" not in condition
                    ):
                        raise ConfigError("invalid rule condition")
                    if condition["op"] in {"in", "not_in"} and not isinstance(
                        condition["value"], list
                    ):
                        raise ConfigError("membership operators require list values")
                    if condition["op"] == "gte" and type(condition["value"]) not in (
                        int,
                        float,
                    ):
                        raise ConfigError("gte requires a numeric value")
        visiting, done = set(), set()

        def visit(name):
            if name in visiting:
                raise ConfigError("cyclic flag prerequisites")
            if name in done:
                return
            visiting.add(name)
            for dep in cfg["flags"][name].get("requires", {}):
                visit(dep)
            visiting.remove(name)
            done.add(name)

        for name in cfg["flags"]:
            visit(name)

    def flags(self):
        return sorted(self._config["flags"])

    @staticmethod
    def _matches(condition, attributes):
        name = condition["attribute"]
        if name not in attributes:
            return False
        actual, expected = attributes[name], condition["value"]
        op = condition["op"]
        if op == "eq":
            return type(actual) is type(expected) and actual == expected
        if op in {"in", "not_in"}:
            member = any(
                type(actual) is type(item) and actual == item for item in expected
            )
            return member if op == "in" else not member
        if op == "gte":
            return type(actual) in (int, float) and actual >= expected
        if op == "contains":
            return (
                (isinstance(actual, str) and isinstance(expected, str))
                or isinstance(actual, list)
            ) and expected in actual
        return False

    def evaluate(self, flag, subject, attributes=None):
        if not isinstance(subject, str) or not subject or len(subject) > 512:
            raise ValueError("subject must be a nonempty string up to 512 characters")
        if not isinstance(flag, str):
            raise ValueError("flag must be a string")
        if attributes is None:
            attributes = {}
        if not isinstance(attributes, dict):
            raise ValueError("attributes must be an object")
        memo = {}

        def decide(name):
            if name in memo:
                return memo[name]
            definition = self._config["flags"].get(name)
            if definition is None:
                raise KeyError(name)
            selected = definition["default"]
            reason = "default"
            trace = []
            if not definition.get("enabled", True):
                reason = "disabled"
            else:
                blocked = False
                for dep, expected in sorted(definition.get("requires", {}).items()):
                    result = decide(dep)
                    ok = result["variant"] == expected
                    trace.append({"prerequisite": dep, "matched": ok})
                    if not ok:
                        blocked = True
                if blocked:
                    reason = "prerequisite_failed"
                else:
                    for rule in definition.get("rules", []):
                        matches = all(
                            self._matches(c, attributes) for c in rule.get("when", [])
                        )
                        # Rule ID is part of the salt, making cohorts independent per rule.
                        cohort = bucket(
                            name,
                            subject,
                            json.dumps(
                                [self._config.get("salt", ""), rule["id"]],
                                separators=(",", ":"),
                            ),
                        )
                        included = matches and cohort < rule.get("rollout", 10000)
                        trace.append(
                            {
                                "rule": rule["id"],
                                "conditions_matched": matches,
                                "bucket": cohort,
                                "included": included,
                            }
                        )
                        if included:
                            selected, reason = rule["variant"], "rule:" + rule["id"]
                            break
            result = {
                "flag": name,
                "variant": selected,
                "value": copy.deepcopy(definition["variants"][selected]),
                "reason": reason,
                "trace": trace,
                "revision": self.revision,
            }
            memo[name] = result
            return result

        return decide(flag)


class Store:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._counts = Counter()
        self._engine = Engine(self._read())

    def _read(self):
        with open(self.path) as source:
            return json.load(source)

    def reload(self):
        candidate = Engine(self._read())
        with self._lock:
            self._engine = candidate
        return candidate.revision

    def snapshot(self):
        with self._lock:
            return self._engine

    def evaluate(self, flag, subject, attributes=None):
        result = self.snapshot().evaluate(flag, subject, attributes)
        with self._lock:
            self._counts[(result["revision"], flag, result["variant"])] += 1
        return result

    def metrics(self):
        with self._lock:
            return [
                {"revision": r, "flag": f, "variant": v, "evaluations": count}
                for (r, f, v), count in sorted(self._counts.items())
            ]
