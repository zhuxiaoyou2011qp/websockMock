#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check the example/ fixtures against templates/cleanfloor.template.json.

This is deliberately a separate checker from poc/matcher.py: it demonstrates
what the readme template needed to gain in order to describe the cleanfloor
protocol (command name, weak correlation, array frames, server pushes).

Run:  python poc/cleanfloor_check.py
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from matcher import jeq, jtype  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "templates" / "cleanfloor.template.json"
_ABSENT = object()

FIXTURES = [
    ("request", "cleanfloorclient/sender/getTaskList.json"),
    ("reply", "cleanfloorserver/reply/getTaskList.json"),
    ("push", "cleanfloorserver/time/uploadTimelyData.json"),
    ("push", "cleanfloorserver/time/uploadCurTaskInfo.json"),
    ("push", "cleanfloorserver/time/uploadManualCleanData.json"),
]


# ------------------------------------------------------------------ plumbing
def load_json(path):
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def get_path(message, path):
    current = message
    for segment in path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return _ABSENT
        current = current[segment]
    return current


def normalize(template, message):
    record = {}
    for role, spec in template["protocol"]["fields"].items():
        for path in spec.get("paths", [role]):
            value = get_path(message, path)
            if value is not _ABSENT:
                record[role] = {"present": True, "value": value, "path": path}
                break
        else:
            record[role] = {"present": False, "value": None, "path": None}
    return record


# ------------------------------------------------------------------- matcher
def check(op, present, value):
    if isinstance(op, dict):
        if "$absent" in op:
            return (True, None) if not present else (False, "expected absent")
        if "$exists" in op:
            wanted = bool(op["$exists"])
            if present != wanted:
                return False, f"exists expected {wanted}, got {present}"
            if present and "match" in op:
                return check_object(op["match"], value)
            return True, None
        if "$any" in op:
            return (True, None) if present else (False, "missing")
        if "$type" in op:
            if not present:
                return False, f"missing, expected {op['$type']}"
            return (True, None) if jtype(value) == op["$type"] else (False, f"type {jtype(value)} != {op['$type']}")
        if "$ne" in op:
            if not present:
                return False, "missing"
            return (True, None) if not jeq(value, op["$ne"]) else (False, f"equals {op['$ne']!r}")
        if "$each" in op:
            if not present:
                return False, "missing"
            if jtype(value) != "array":
                return False, f"expected array, got {jtype(value)}"
            for index, item in enumerate(value):
                ok, detail = check(op["$each"], True, item)
                if not ok:
                    return False, f"[{index}] {detail}"
            return True, None
        if "$match" in op:
            if not present:
                return False, "missing"
            return check_object(op["$match"], value)
        if not present:
            return False, "missing"
        return (True, None) if jeq(value, op) else (False, "object mismatch")
    if not present:
        return False, "missing"
    return (True, None) if jeq(value, op) else (False, f"got {value!r}, expected {op!r}")


def check_object(spec, actual):
    if not isinstance(actual, dict):
        return False, f"expected object, got {jtype(actual)}"
    for key, sub_op in spec.items():
        ok, detail = check(sub_op, key in actual, actual.get(key))
        if not ok:
            return False, f"{key}: {detail}"
    return True, None


# ----------------------------------------------------------------- scenarios
def split_frame(raw):
    """Return (body, wrapped, error). Array frames carry exactly one message here."""
    if isinstance(raw, list):
        if len(raw) != 1:
            return None, True, f"array frame has {len(raw)} elements; only single-element frames are handled"
        return raw[0], True, None
    return raw, False, None


def pick_scenario(template, record, kind):
    for scenario in template["scenarios"]:
        if scenario["kind"] != kind:
            continue
        matched = True
        for role, op in scenario["when"].items():
            entry = record[role]
            ok, _ = check(op, entry["present"], entry["value"])
            if not ok:
                matched = False
                break
        if matched:
            return scenario
    return None


def check_message(template, raw, kind):
    body, wrapped, frame_error = split_frame(raw)
    if frame_error:
        return [frame_error], None
    record = normalize(template, body)
    scenario = pick_scenario(template, record, kind)
    if scenario is None:
        return [f"no scenario matched (type={record['type']['value']!r})"], None

    failures = []
    if scenario.get("frame") == "array" and not wrapped:
        failures.append("expected an array frame")
    if scenario.get("frame") != "array" and wrapped:
        failures.append("unexpected array frame")

    for role, op in scenario["expect"].items():
        entry = record[role]
        ok, detail = check(op, entry["present"], entry["value"])
        if not ok:
            failures.append(f"{role}: {detail}")
    return failures, scenario


def verify_pair(template, request_raw, reply_raw):
    request_body, _, request_frame_error = split_frame(request_raw)
    reply_body, _, reply_frame_error = split_frame(reply_raw)
    if request_frame_error or reply_frame_error:
        return [e for e in (request_frame_error, reply_frame_error) if e]

    request_record = normalize(template, request_body)
    reply_record = normalize(template, reply_body)
    failures = []
    for role in template["protocol"]["correlation"]["roles"]:
        left, right = request_record[role], reply_record[role]
        if not left["present"] or not right["present"]:
            failures.append(f"correlation role '{role}' missing on one side")
        elif jtype(left["value"]) != jtype(right["value"]):
            failures.append(f"correlation type mismatch on '{role}'")
        elif not jeq(left["value"], right["value"]):
            failures.append(f"correlation value mismatch on '{role}'")
    return failures


# ----------------------------------------------------------------- mutations
def mutate_reply_status_to_string(body):
    body["status"] = "0"


def mutate_reply_task_missing_name(body):
    body["data"]["tasks"][0].pop("name")


def mutate_reply_tasks_not_array(body):
    body["data"]["tasks"] = {"oops": 1}


def mutate_request_missing_dest(body):
    body.pop("dest", None)


def mutate_push_missing_cur_pose(body):
    body["data"].pop("curPose", None)


NEGATIVE_CASES = [
    ("reply", "reply status becomes string", mutate_reply_status_to_string),
    ("reply", "reply task missing name", mutate_reply_task_missing_name),
    ("reply", "reply tasks is not an array", mutate_reply_tasks_not_array),
    ("request", "request missing dest", mutate_request_missing_dest),
    ("push", "push missing curPose", mutate_push_missing_cur_pose),
]


# ---------------------------------------------------------------------- demo
def pad(text, width):
    text = str(text)
    return text + " " * max(0, width - len(text))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    template = load_template()
    header = pad("fixture", 52) + pad("kind", 9) + pad("scenario", 30) + pad("frame", 9) + pad("expect", 8) + pad("actual", 8) + "detail"
    print(header)
    print("-" * len(header))

    failures = []
    positive_total = positive_passed = 0
    loaded = {}

    for kind, relative in FIXTURES:
        raw = load_json(ROOT / "example" / relative)
        loaded[relative] = raw
        problems, scenario = check_message(template, raw, kind)
        positive_total += 1
        ok = not problems
        positive_passed += 1 if ok else 0
        frame = "array" if isinstance(raw, list) else "object"
        print(
            pad(relative, 52) + pad(kind, 9) + pad(scenario["id"] if scenario else "-", 30)
            + pad(frame, 9) + pad("PASS", 8) + pad("PASS" if ok else "FAIL", 8)
            + ("ok" if ok else "; ".join(problems))
        )
        if not ok:
            failures.append((relative, problems))

    pair_problems = verify_pair(
        template,
        loaded["cleanfloorclient/sender/getTaskList.json"],
        loaded["cleanfloorserver/reply/getTaskList.json"],
    )
    positive_total += 1
    positive_passed += 1 if not pair_problems else 0
    print(
        pad("pair: getTaskList request -> reply", 52) + pad("pair", 9) + pad("correlation=type", 30)
        + pad("-", 9) + pad("PASS", 8) + pad("PASS" if not pair_problems else "FAIL", 8)
        + ("ok (weak: no unique id)" if not pair_problems else "; ".join(pair_problems))
    )
    if pair_problems:
        failures.append(("pair", pair_problems))

    for kind, name, mutator in NEGATIVE_CASES:
        source = {
            "reply": "cleanfloorserver/reply/getTaskList.json",
            "request": "cleanfloorclient/sender/getTaskList.json",
            "push": "cleanfloorserver/time/uploadTimelyData.json",
        }[kind]
        raw = copy.deepcopy(loaded[source])
        body = raw[0] if isinstance(raw, list) else raw
        mutator(body)
        problems, _ = check_message(template, raw, kind)
        positive_total += 1
        caught = bool(problems)
        positive_passed += 1 if caught else 0
        print(
            pad(source, 52) + pad(kind, 9) + pad(name, 30)
            + pad("-", 9) + pad("FAIL", 8) + pad("FAIL" if caught else "PASS", 8)
            + ("caught: " + "; ".join(problems) if caught else "NOT CAUGHT - too lenient")
        )
        if not caught:
            failures.append((source, [name]))

    print("-" * len(header))
    print(f"positive: {positive_passed}/{positive_total} passed or caught")
    if failures:
        print("\nunexpected results:")
        for item in failures:
            print(" -", item[0], item[1])
        return 1
    return 0


def load_template():
    return load_json(TEMPLATE_PATH)


if __name__ == "__main__":
    sys.exit(main())
