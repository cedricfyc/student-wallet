from studentwallet.xml_parser import parse_tool_calls, strip_thinking


def test_json_layout():
    r = parse_tool_calls(
        'Sure.\n<tool_call>{"name": "retrieve_expenses", '
        '"arguments": {"account_id": 1, "category": "Food"}}</tool_call>'
    )
    assert r.errors == []
    assert r.calls[0].name == "retrieve_expenses"
    assert r.calls[0].arguments == {"account_id": 1, "category": "Food"}
    assert r.text == "Sure."


def test_xml_layout_converts_scalars():
    r = parse_tool_calls(
        "<tool_call><name>add_expense</name><arguments>"
        "<account_id>1</account_id><amount>12.50</amount>"
        "<merchant>Mensa &amp; Cafe</merchant><date>2026-12-07</date>"
        "</arguments></tool_call>"
    )
    args = r.calls[0].arguments
    assert args["account_id"] == 1 and args["amount"] == 12.5
    assert args["merchant"] == "Mensa & Cafe"
    assert args["date"] == "2026-12-07"          # stays a string


def test_nested_arguments():
    r = parse_tool_calls(
        "<tool_call><name>simulate_budget_scenario</name><arguments>"
        "<changes><Food>-50</Food><Fun>-20</Fun></changes></arguments></tool_call>"
    )
    assert r.calls[0].arguments == {"changes": {"Food": -50, "Fun": -20}}


def test_multiple_and_unclosed():
    r = parse_tool_calls(
        '<tool_call>{"name": "a", "arguments": {}}</tool_call>'
        '<tool_call>{"name": "b", "arguments": {}}'
    )
    assert [c.name for c in r.calls] == ["a", "b"]


def test_malformed_reports_error():
    r = parse_tool_calls("<tool_call>{not json}</tool_call>")
    assert r.calls == [] and len(r.errors) == 1


def test_plain_answer_has_no_calls():
    r = parse_tool_calls("You spent 12 EUR today.")
    assert r.calls == [] and r.errors == [] and r.text == "You spent 12 EUR today."


def test_strip_thinking():
    assert strip_thinking("<think>hmm</think>Hello") == "Hello"
    assert strip_thinking("reasoning only</think>Hello") == "Hello"
