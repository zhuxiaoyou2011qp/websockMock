"""JSON helpers: type-strict equality, path access, placeholders, formatting."""

from __future__ import annotations

import json
import re
from typing import Any

from .config import CORRELATION_KEYS, JSON_INDENT, RESULT_KEYS, TYPE_KEYS

_PLACEHOLDER = re.compile(r"\$\{([^}]+)\}")
_MISSING = object()


class PlaceholderError(ValueError):
    """Raised when a ${...} placeholder cannot be resolved."""


def jtype(value: Any) -> str:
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


def jeq(left: Any, right: Any) -> bool:
    """Type-strict JSON equality: True != 1, 1 == 1.0."""
    left_type, right_type = jtype(left), jtype(right)
    if left_type != right_type:
        return False
    if left_type == "object":
        return set(left) == set(right) and all(jeq(left[key], right[key]) for key in left)
    if left_type == "array":
        return len(left) == len(right) and all(jeq(a, b) for a, b in zip(left, right))
    if left_type == "number":
        return float(left) == float(right)
    if left_type == "null":
        return True
    return left == right


def get_path(payload: Any, path: str) -> tuple[bool, Any]:
    """Read a dotted path (``data.task.id``); supports list indices."""
    current = payload
    for segment in path.split("."):
        if isinstance(current, dict):
            if segment not in current:
                return False, None
            current = current[segment]
        elif isinstance(current, list):
            try:
                index = int(segment)
            except ValueError:
                return False, None
            if index < 0 or index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def first_present(payload: Any, keys: tuple[str, ...]) -> tuple[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    for key in keys:
        if key in payload:
            return key, payload[key]
    return None


def type_of(payload: Any) -> str | None:
    found = first_present(payload, TYPE_KEYS)
    if found is None:
        return None
    value = found[1]
    return value if isinstance(value, str) else str(value)


def correlation_of(payload: Any) -> tuple[str, Any] | None:
    return first_present(payload, CORRELATION_KEYS)


def result_of(payload: Any) -> tuple[str, Any] | None:
    return first_present(payload, RESULT_KEYS)


def looks_like_reply(payload: Any) -> bool:
    return isinstance(payload, dict) and any(key in payload for key in RESULT_KEYS)


def iter_messages(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if payload is None:
        return []
    return [payload]


def substitute_placeholders(value: Any, source: Any) -> Any:
    """Replace ``${path}`` inside strings with values from ``source``.

    A string that is exactly one placeholder keeps the original JSON type;
    embedded placeholders are stringified. Missing paths raise PlaceholderError.
    """
    if isinstance(value, str):
        match = _PLACEHOLDER.fullmatch(value.strip())
        if match:
            found, resolved = get_path(source, match.group(1).strip())
            if not found:
                raise PlaceholderError(f"占位符无法解析: ${{{match.group(1)}}}")
            return resolved

        def replace(inner: re.Match[str]) -> str:
            found, resolved = get_path(source, inner.group(1).strip())
            if not found:
                raise PlaceholderError(f"占位符无法解析: ${{{inner.group(1)}}}")
            return resolved if isinstance(resolved, str) else json.dumps(resolved, ensure_ascii=False)

        return _PLACEHOLDER.sub(replace, value)
    if isinstance(value, dict):
        return {key: substitute_placeholders(item, source) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute_placeholders(item, source) for item in value]
    return value


def echo_fields(reply_payload: dict, incoming_payload: Any, keys: tuple[str, ...] | list[str]) -> dict:
    """Copy incoming values into reply keys that exist but are empty."""
    if not isinstance(incoming_payload, dict):
        return reply_payload
    for key in keys:
        if key in reply_payload and key in incoming_payload:
            current = reply_payload[key]
            if current is None or current == "":
                reply_payload[key] = incoming_payload[key]
    return reply_payload


def sanitize_filename(name: str, fallback: str = "item") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip().strip(".")
    cleaned = cleaned.replace(" ", "_")
    if not cleaned:
        cleaned = fallback
    return cleaned[:80]


def pretty(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=JSON_INDENT, default=str)


def compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def parse_text(text: str) -> Any:
    return json.loads(text)


def summarize(text: str, limit: int = 80) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def typed_key(key: str, value: Any) -> str:
    kind = jtype(value)
    if kind == "number":
        # 1 and 1.0 are the same correlation value (both JSON numbers).
        encoded = repr(float(value))
    else:
        try:
            encoded = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            encoded = repr(value)
    return f"{key}:{kind}:{encoded}"
