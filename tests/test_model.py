"""Parsing the hub's answers."""

import pytest
from elero_centero.model import Movement, ResponseError, parse_shutters, split_response

# The shape of a real GetStates answer (timestamps are made up).
GET_STATES = (
    '{XC_SUC}[{"type":"EVENT","adr":"FF","state":"0"},'
    '{"type":"ER","sid":"01","adr":"03","state":"100B","ts":{"m":"6B000010"}},'
    '{"type":"ER","sid":"02","adr":"02","state":"1001","ts":{"m":"6B000020"}},'
    '{"type":"EVENT","adr":"02","state":"0"},{"type":"EVENT","adr":"01","state":"0"},'
    '{"type":"ER","sid":"03","adr":"04","state":"1002","ts":{"m":"6B000030"}},'
    '{"type":"ER","sid":"04","adr":"01","state":"100A","ts":{"m":"6B000040"}},'
    '{"type":"EVENT","adr":"03","state":"0"}]'
)


def test_get_states():
    marker, payload = split_response(GET_STATES)
    assert marker == "XC_SUC"
    shutters = parse_shutters(payload)
    assert sorted(shutters) == ["01", "02", "03", "04"]
    assert shutters["03"].sid == "01"
    assert shutters["03"].movement is Movement.CLOSING
    assert shutters["02"].movement is Movement.OPEN
    assert shutters["04"].movement is Movement.CLOSED
    assert shutters["01"].movement is Movement.OPENING
    assert shutters["01"].updated == 0x6B000040
    assert shutters["04"].status_name == "bottom"


def test_access_denied_answer():
    marker, payload = split_response('{"XC_ERR":{"code":"000007","msg":"access denied"}}')
    assert marker == "XC_ERR"
    assert payload == {"code": "000007", "msg": "access denied"}


def test_prefixed_error_and_empty_success():
    assert split_response('{XC_ERR}{"code":"000003","msg":"x"}') == ("XC_ERR", {"code": "000003", "msg": "x"})
    assert split_response("{XC_SUC}") == ("XC_SUC", None)


@pytest.mark.parametrize("text", ["<html>", "{XC_SUC}[not json", ""])
def test_unexpected_answers(text):
    with pytest.raises(ResponseError):
        split_response(text)


def test_unknown_and_odd_entries():
    shutters = parse_shutters(
        [
            {"type": "ER", "adr": "05", "state": "1099"},
            {"type": "ER", "adr": "zz", "state": "1001"},
            {"type": "ER", "adr": "06"},
            {"type": "IT", "adr": "010203", "state": "01"},
            "junk",
        ]
    )
    assert list(shutters) == ["05"]
    assert shutters["05"].movement is Movement.UNKNOWN
    assert shutters["05"].status_name == "code_99"
    assert shutters["05"].updated is None


def test_not_a_list():
    with pytest.raises(ResponseError):
        parse_shutters({"type": "ER"})
