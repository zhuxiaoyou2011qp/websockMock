#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reference matcher for templates/ws-json-echo.template.json.

Proves that ONE template + TWO/THREE protocol variants can validate both
message formats from readme.md (case 1 and case 2), and that the variants'
reply layouts are still enforced strictly.

Run:  python poc/matcher.py
Exit: 0 when every positive case passes and every negative case fails.
"""

from __future__ import annotations

import copy
import json
import operator
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "templates" / "ws-json-echo.template.json"

_ABSENT = object()


# ---------------------------------------------------------------- json helpers
def jtype(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "unknown"


def jeq(left, right):
    """Type-strict JSON equality: True and 1 are different, 1 and 1.0 are equal."""
    left_type, right_type = jtype(left), jtype(right)
    if left_type != right_type:
        return False
    if left_type == "object":
        return set(left) == set(right) and all(jeq(left[k], right[k]) for k in left)
    if left_type == "array":
        return len(left) == len(right) and all(jeq(a, b) for a, b in zip(left, right))
    if left_type == "number":
        return float(left) == float(right)
    if left_type == "null":
        return True
    return left == right


def get_path(message, path):
    current = message
    for segment in path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return _ABSENT
        current = current[segment]
    return current


def set_path(message, path, value):
    segments = path.split(".")
    current = message
    for segment in segments[:-1]:
        current = current.setdefault(segment, {})
    current[segments[-1]] = value


# ------------------------------------------------------------------ normalizer
class Normalizer:
    """Map a physical message onto canonical roles (reqId/source/dest/result/data/errorInfo)."""

    def __init__(self, protocol):
        self.protocol = protocol
        self.fields = protocol["fields"]

    def _pick(self, message, role):
        for path in self.fields[role].get("paths", [role]):
            value = get_path(message, path)
            if value is not _ABSENT:
                return path, value
        return None, None

    def normalize(self, message):
        record = {}
        for role in self.fields:
            if role == "errorInfo":
                continue
            path, value = self._pick(message, role)
            record[role] = {"present": path is not None, "value": value, "path": path}

        gate = self.protocol.get("errorGate") or {}
        error_mode = False
        if gate:
            result = record.get(gate["field"]) or {"present": False}
            if result["present"]:
                error_mode = not any(jeq(result["value"], ok) for ok in gate.get("success", [0]))

        if error_mode:
            path, value = self._pick(message, "errorInfo")
            record["errorInfo"] = {"present": path is not None, "value": value, "path": path}
        else:
            record["errorInfo"] = {"present": False, "value": None, "path": None}

        record["_error_mode"] = error_mode
        return record


# --------------------------------------------------------------------- matcher
def evaluate(op, present, value, request_record):
    """Evaluate one expectation operator. Returns (ok, detail)."""
    if isinstance(op, dict):
        if "$exists" in op:
            wanted = bool(op["$exists"])
            if present != wanted:
                return False, f"exists expected {wanted}, got {present}"
            if not present:
                return True, None
            if "match" in op:
                return check_object(op["match"], value, request_record)
            return True, None

        if "$absent" in op:
            return (True, None) if not present else (False, "expected absent but present")

        if "$any" in op:
            return (True, None) if present else (False, "required value missing")

        if "$echo" in op or "$swap" in op:
            role = op.get("$echo", op.get("$swap"))
            source = request_record.get(role) or {"present": False, "value": None}
            if not source["present"]:
                return (True, None) if not present else (False, f"request has no '{role}', reply must not have it either")
            if not present:
                return False, f"missing echo/swap of request.{role}"
            if jtype(value) != jtype(source["value"]):
                return False, f"type mismatch: got {jtype(value)}, request.{role} is {jtype(source['value'])}"
            if not jeq(value, source["value"]):
                return False, f"value mismatch: got {value!r}, request.{role} is {source['value']!r}"
            return True, None

        if "$type" in op:
            if not present:
                return False, f"missing value, expected {op['$type']}"
            return (True, None) if jtype(value) == op["$type"] else (False, f"type is {jtype(value)}, expected {op['$type']}")

        if "$ne" in op:
            if not present:
                return False, "missing value"
            return (True, None) if not jeq(value, op["$ne"]) else (False, f"value equals forbidden {op['$ne']!r}")

        for symbol, function in (("$gt", operator.gt), ("$gte", operator.ge), ("$lt", operator.lt), ("$lte", operator.le)):
            if symbol in op:
                if not present or jtype(value) != "number":
                    return False, f"{symbol} needs a number"
                return (True, None) if function(value, op[symbol]) else (False, f"{value} is not {symbol[1:]} {op[symbol]}")

        if "$match" in op:
            if not present:
                return False, "missing value"
            return check_object(op["$match"], value, request_record)

        if not present:
            return False, "missing value"
        return (True, None) if jeq(value, op) else (False, f"object mismatch: got {value!r}")

    if not present:
        return False, "missing value"
    return (True, None) if jeq(value, op) else (False, f"got {value!r}, expected {op!r}")


def check_object(spec, actual, request_record):
    if not isinstance(actual, dict):
        return False, f"expected object, got {jtype(actual)}"
    for key, sub_op in spec.items():
        ok, detail = evaluate(sub_op, key in actual, actual.get(key), request_record)
        if not ok:
            return False, f"{key}: {detail}"
    return True, None


def condition_matches(condition, reply_record, request_record):
    for role, op in condition.items():
        entry = reply_record.get(role) or {"present": False, "value": None}
        ok, _ = evaluate(op, entry["present"], entry["value"], request_record)
        if not ok:
            return False
    return True


# ------------------------------------------------------------------- template
def load_template(path=TEMPLATE_PATH):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def variant_of(template, variant_id):
    for variant in template["protocol"]["variants"]:
        if variant["id"] == variant_id:
            return variant
    raise KeyError(f"unknown variant: {variant_id}")


def resolve_vars(scenario, variant_id):
    resolved = {}
    for key, value in scenario["vars"].items():
        if isinstance(value, dict) and "$byVariant" in value:
            value = value["$byVariant"].get(variant_id, value.get("default"))
        resolved[key] = copy.deepcopy(value)
    return resolved


def render_request(template, variant, variables):
    request = {}
    for role, physical_name in variant["requestKeys"].items():
        if role in variables:
            request[physical_name] = copy.deepcopy(variables[role])
    return request


# ---------------------------------------------------------------- verification
def correlate(protocol, request_record, reply_record):
    role = (protocol.get("correlation") or {}).get("role", "reqId")
    request_entry = request_record.get(role) or {"present": False}
    reply_entry = reply_record.get(role) or {"present": False}
    failures = []
    if not request_entry["present"]:
        failures.append(f"request missing correlation field '{role}'")
    if not reply_entry["present"]:
        failures.append(f"reply missing correlation field '{role}'")
    if failures:
        return failures
    if jtype(request_entry["value"]) != jtype(reply_entry["value"]):
        failures.append(
            f"correlation type mismatch: request {jtype(request_entry['value'])} "
            f"vs reply {jtype(reply_entry['value'])}"
        )
    elif not jeq(request_entry["value"], reply_entry["value"]):
        failures.append("correlation value mismatch")
    return failures


def verify(template, request_message, reply_message, variant_id=None):
    protocol = template["protocol"]
    normalizer = Normalizer(protocol)
    request_record = normalizer.normalize(request_message)
    reply_record = normalizer.normalize(reply_message)

    failures = correlate(protocol, request_record, reply_record)
    if failures:
        return failures

    branch = None
    for candidate in template["scenario"]["branches"]:
        if condition_matches(candidate.get("when", {}), reply_record, request_record):
            branch = candidate
            break
    if branch is None:
        result = reply_record.get("result") or {"present": False, "value": None}
        return [f"no branch matched reply (result={'absent' if not result['present'] else result['value']!r})"]

    for role, op in branch["expect"].items():
        entry = reply_record.get(role) or {"present": False, "value": None}
        ok, detail = evaluate(op, entry["present"], entry["value"], request_record)
        if not ok:
            failures.append(f"[{branch['id']}] {role}: {detail or 'unexpected value'}")

    if protocol.get("strictLayout") and variant_id:
        layout = variant_of(template, variant_id)["replyLayout"]
        declared = layout.get("errorInfo")
        entry = reply_record["errorInfo"]
        if declared and entry["present"] and entry["path"] != declared:
            failures.append(
                f"[{branch['id']}] errorInfo found at '{entry['path']}', "
                f"layout requires '{declared}'"
            )
    return failures


# ------------------------------------------------------------- mock & mutation
ERROR_INFO = {"code": 33445, "msg": "dfdf"}


def mock_reply(request_message, template, variant, error=False):
    """Toy server: echo/swap per the variant's replyLayout."""
    request_record = Normalizer(template["protocol"]).normalize(request_message)
    layout = variant["replyLayout"]
    reply = {}

    def put(role, value):
        path = layout.get(role)
        if path:
            set_path(reply, path, value)

    put("reqId", request_record["reqId"]["value"])
    if request_record["source"]["present"]:
        put("source", request_record["dest"]["value"])
    if request_record["dest"]["present"]:
        put("dest", request_record["source"]["value"])
    put("result", 500 if error else 0)
    data = copy.deepcopy(request_record["data"]["value"]) if request_record["data"]["present"] else {}
    put("data", data)
    if error:
        put("errorInfo", dict(ERROR_INFO))
    return reply


def mutate_reqid_type(reply, variant):
    key = variant["replyLayout"]["reqId"]
    reply[key] = str(reply[key]) if isinstance(reply[key], int) else reply[key]


def mutate_reqid_value(reply, variant):
    key = variant["replyLayout"]["reqId"]
    reply[key] = reply[key] + 1


def mutate_no_swap(reply, variant):
    layout = variant["replyLayout"]
    source, dest = layout.get("source"), layout.get("dest")
    if source in reply and dest in reply:
        reply[source], reply[dest] = reply[dest], reply[source]


def mutate_errorinfo_outer(reply, variant):
    """Wrong place for the compact layout: move data.errorInfo to the root."""
    data = reply.get("data")
    if isinstance(data, dict) and "errorInfo" in data:
        reply["errorInfo"] = data.pop("errorInfo")


def mutate_errorinfo_inner(reply, variant):
    """Wrong place for the envelope layout: move root errorInfo under data."""
    if "errorInfo" in reply:
        reply.setdefault("data", {})["errorInfo"] = reply.pop("errorInfo")


def mutate_missing_result(reply, variant):
    reply.pop(variant["replyLayout"]["result"], None)


def mutate_missing_source(reply, variant):
    reply.pop(variant["replyLayout"].get("source"), None)


def mutate_business_data(reply, variant):
    data = reply.get("data") or {}
    if "orderId" in data:
        data["orderId"] = "WRONG"


# ----------------------------------------------------------------------- demo
NEGATIVE_CASES = [
    ("compact", "success", "reply reqId becomes string", mutate_reqid_type),
    ("compact", "success", "reply reqId value changed", mutate_reqid_value),
    ("envelope", "success", "source/dest not swapped", mutate_no_swap),
    ("envelope", "success", "source field dropped", mutate_missing_source),
    ("envelope", "success", "business data mismatch", mutate_business_data),
    ("compact", "success", "result field missing", mutate_missing_result),
    ("compact", "error", "errorInfo at wrong place", mutate_errorinfo_outer),
    ("envelope", "error", "errorInfo at wrong place", mutate_errorinfo_inner),
]


def pad(text, width):
    text = str(text)
    return text + " " * max(0, width - len(text))


def main():
    template = load_template()
    variant_ids = [variant["id"] for variant in template["protocol"]["variants"]]
    header = pad("variant", 16) + pad("reply", 9) + pad("case", 34) + pad("expect", 8) + pad("actual", 8) + "detail"
    print(header)
    print("-" * len(header))

    positive_total = positive_passed = 0
    negative_total = negative_passed = 0
    failures = []

    for variant_id in variant_ids:
        variant = variant_of(template, variant_id)
        variables = resolve_vars(template["scenario"], variant_id)
        request = render_request(template, variant, variables)
        for kind in ("success", "error"):
            reply = mock_reply(request, template, variant, error=(kind == "error"))
            problems = verify(template, request, reply, variant_id)
            positive_total += 1
            ok = not problems
            positive_passed += 1 if ok else 0
            print(
                pad(variant_id, 16) + pad(kind, 9) + pad("positive", 34)
                + pad("PASS", 8) + pad("PASS" if ok else "FAIL", 8)
                + ("ok" if ok else "; ".join(problems))
            )
            if not ok:
                failures.append((variant_id, kind, problems))

    for variant_id, kind, name, mutator in NEGATIVE_CASES:
        variant = variant_of(template, variant_id)
        variables = resolve_vars(template["scenario"], variant_id)
        request = render_request(template, variant, variables)
        reply = mock_reply(request, template, variant, error=(kind == "error"))
        mutator(reply, variant)
        problems = verify(template, request, reply, variant_id)
        negative_total += 1
        caught = bool(problems)
        negative_passed += 1 if caught else 0
        print(
            pad(variant_id, 16) + pad(kind, 9) + pad(name, 34)
            + pad("FAIL", 8) + pad("FAIL" if caught else "PASS", 8)
            + ("caught: " + "; ".join(problems) if caught else "NOT CAUGHT - template too lenient")
        )
        if not caught:
            failures.append((variant_id, kind, name))

    print("-" * len(header))
    print(f"positive: {positive_passed}/{positive_total} passed")
    print(f"negative: {negative_passed}/{negative_total} caught")
    if failures:
        print("\nunexpected results:")
        for item in failures:
            print(" -", item)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
