import pytest

from studentwallet.budget import AgentBudget, BudgetExceeded, BudgetPolicy


def make(**kw):
    return AgentBudget(BudgetPolicy(**kw))


def test_charges_accumulate_and_turn_resets():
    b = make(turn_limit=10, session_limit=100)
    b.charge_llm_call()
    b.charge_tool("x", 3, is_write=False)
    assert b.turn_spent == 4 and b.session_spent == 4
    b.start_turn()
    assert b.turn_spent == 0 and b.session_spent == 4


def test_turn_limit():
    b = make(turn_limit=5)
    b.charge_tool("x", 3, False)
    with pytest.raises(BudgetExceeded) as e:
        b.charge_tool("y", 3, False)
    assert e.value.scope == "turn"
    assert b.turn_spent == 3            # failed charge spends nothing


def test_session_limit():
    b = make(turn_limit=100, session_limit=6)
    b.charge_tool("x", 5, False)
    b.start_turn()
    with pytest.raises(BudgetExceeded) as e:
        b.charge_tool("y", 5, False)
    assert e.value.scope == "session"


def test_step_limit():
    b = make(max_steps_per_turn=2)
    b.charge_llm_call()
    b.charge_llm_call()
    with pytest.raises(BudgetExceeded) as e:
        b.charge_llm_call()
    assert e.value.scope == "steps"


def test_write_limit():
    b = make(max_writes_per_turn=1, turn_limit=100)
    b.charge_tool("add", 5, True)
    with pytest.raises(BudgetExceeded) as e:
        b.check_tool(5, True)
    assert e.value.scope == "writes"
    b.check_tool(1, False)              # reads are still fine


def test_check_does_not_charge():
    b = make()
    b.check_tool(5, True)
    assert b.turn_spent == 0 and b.writes_this_turn == 0
