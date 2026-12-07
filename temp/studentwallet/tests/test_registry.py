import pytest

from studentwallet.tools import REGISTRY, ToolError, ToolKind
from studentwallet.tools.registry import ToolRegistry, tool

EXPECTED = {
    "read": 9, "plan": 8, "write": 9,
}


def test_all_26_tools_registered():
    assert len(REGISTRY.all()) == 26
    for kind, n in EXPECTED.items():
        assert sum(1 for s in REGISTRY.all() if s.kind.value == kind) == n


def test_costs_and_confirmation():
    assert REGISTRY.get("retrieve_account_balance").cost == 1
    assert REGISTRY.get("predict_overspending").cost == 3
    assert REGISTRY.get("add_expense").cost == 5
    for name in ("remove_expense", "modify_expense", "remove_recurring_expense", "set_budget"):
        assert REGISTRY.get(name).requires_confirmation
    assert not REGISTRY.get("add_expense").requires_confirmation


def test_every_tool_has_description_and_documented_args():
    for spec in REGISTRY.all():
        assert spec.description, spec.name
        for p in spec.params:
            assert p.description, f"{spec.name}.{p.name} lacks an Args: entry"


def test_stub_raises_not_implemented():
    with pytest.raises(NotImplementedError):
        REGISTRY.execute("retrieve_transaction_details", {"transaction_id": "7"})


def test_prompt_rendering():
    text = REGISTRY.render_compact()
    assert "retrieve_expenses(account_id:int" in text
    assert "needs user OK" in text


def make_registry():
    reg = ToolRegistry()

    @tool(ToolKind.READ, registry=reg)
    def echo(account_id: int, text: str, flag: bool = False):
        """Echo things back.

        Args:
            account_id: account.
            text: some text.
            flag: a flag.
        """
        return {"account_id": account_id, "text": text, "flag": flag}

    return reg


def test_coercion_and_defaults():
    reg = make_registry()
    out = reg.execute("echo", {"text": 42, "flag": "true"}, defaults={"account_id": "3"})
    assert out == {"account_id": 3, "text": "42", "flag": True}


def test_validation_errors():
    reg = make_registry()
    with pytest.raises(ToolError):
        reg.execute("nope", {})
    with pytest.raises(ToolError):
        reg.execute("echo", {"text": "x"})                       # missing account_id
    with pytest.raises(ToolError):
        reg.execute("echo", {"account_id": 1, "text": "x", "bogus": 1})
    with pytest.raises(ToolError):
        reg.execute("echo", {"account_id": "abc", "text": "x"})  # not an int
