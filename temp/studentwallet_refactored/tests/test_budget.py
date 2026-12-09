from studentwallet.budget import BudgetExceeded, BudgetPolicy, charge, usage


def test_charge_and_usage():
    policy = BudgetPolicy(turn_limit=10, session_limit=20)
    entries = charge([], policy, "turn-1", "session-1", [
        ("llm_call", 1, "llm"),
        ("tool:read", 1, "read"),
    ])
    summary = usage(entries, "turn-1", "session-1")
    assert summary == {"turn": 2, "session": 2, "steps": 1, "writes": 0}


def test_batch_charge_is_all_or_nothing():
    policy = BudgetPolicy(turn_limit=2, session_limit=10)
    try:
        charge([], policy, "turn-1", "session-1", [
            ("llm_call", 1, "llm"),
            ("tool:write", 5, "write"),
        ])
    except BudgetExceeded:
        pass
    else:
        raise AssertionError("Expected BudgetExceeded")
