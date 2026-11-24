import pytest

from ws_mock_client.jsonutil import (
    PlaceholderError,
    echo_fields,
    get_path,
    jeq,
    jtype,
    sanitize_filename,
    substitute_placeholders,
    typed_key,
)


def test_jtype_and_strict_equality():
    assert jtype(True) == "boolean"
    assert jtype(1) == "number"
    assert jtype(1.0) == "number"
    assert jeq(1, 1.0)
    assert not jeq(1, "1")
    assert not jeq(True, 1)
    assert jeq({"a": [1, 2]}, {"a": [1.0, 2]})
    assert not jeq({"a": 1}, {"a": 1, "b": 2})


def test_get_path_with_dict_and_list():
    payload = {"data": {"tasks": [{"name": "a"}]}}
    assert get_path(payload, "data.tasks.0.name") == (True, "a")
    assert get_path(payload, "data.missing") == (False, None)
    assert get_path(payload, "data.tasks.5") == (False, None)


def test_placeholder_whole_string_keeps_type():
    source = {"reqId": 12, "data": {"count": 5}}
    assert substitute_placeholders("${reqId}", source) == 12
    assert substitute_placeholders("${data.count}", source) == 5
    assert isinstance(substitute_placeholders("${reqId}", source), int)


def test_placeholder_inside_text_is_stringified():
    source = {"id": 7}
    assert substitute_placeholders("id-${id}", source) == "id-7"


def test_placeholder_missing_raises():
    with pytest.raises(PlaceholderError):
        substitute_placeholders("${nope}", {})


def test_placeholder_recurses_into_structures():
    source = {"id": "x"}
    value = {"a": ["${id}", {"b": "${id}"}], "c": 1}
    assert substitute_placeholders(value, source) == {"a": ["x", {"b": "x"}], "c": 1}


def test_echo_fields_only_fills_empty_existing_keys():
    reply = {"reqId": "", "id": None, "type": "t"}
    incoming = {"reqId": 12, "id": "abc", "other": 1}
    echo_fields(reply, incoming, ["reqId", "id", "other"])
    assert reply == {"reqId": 12, "id": "abc", "type": "t"}


def test_sanitize_filename():
    assert sanitize_filename('a<b>c:d"e/f\\g|h?i*j') == "a_b_c_d_e_f_g_h_i_j"
    assert sanitize_filename("   ") == "item"


def test_typed_key_distinguishes_types():
    assert typed_key("reqId", 12) != typed_key("reqId", "12")
    assert typed_key("reqId", 1) == typed_key("reqId", 1.0)
