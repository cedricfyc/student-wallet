from studentwallet.memory import (
    ASSISTANT_RESPONSE, TOOL_CALL, USER_QUERY, InMemoryEventStore, MemoryManager, ShortTermMemory,
)


def count(text: str) -> int:
    return len(text) // 4 + 1


def test_trimming_drops_oldest_whole_turns_and_keeps_system():
    mem = ShortTermMemory("SYSTEM", max_tokens=60, count_tokens=count)
    for i in range(10):
        mem.add("user", f"question {i} " + "x" * 40, turn_start=True)
        mem.add("assistant", f"answer {i} " + "y" * 40)
    msgs = mem.messages()
    assert msgs[0] == {"role": "system", "content": "SYSTEM"}
    assert msgs[1]["role"] == "user"                      # never starts mid-turn
    assert "question 9" in msgs[-2]["content"]            # latest turn survives
    assert mem.total_tokens() <= 60 + 20


def test_single_huge_turn_is_still_trimmed_without_crash():
    mem = ShortTermMemory("S", max_tokens=30, count_tokens=count)
    mem.add("user", "q", turn_start=True)
    for _ in range(10):
        mem.add("user", "<tool_response>" + "z" * 40)
    assert len(mem.messages()) >= 2


def test_everything_is_logged_and_restorable():
    store = InMemoryEventStore()
    sid = store.start_session(1, {})
    mm = MemoryManager(store, sid, "SYS", 1000, count)
    t = mm.new_turn_id()
    mm.record_user_query(t, "hi")
    mm.record_tool_call(t, "retrieve_income", {"account_id": 1}, 1)
    mm.record_final_response(t, "hello")
    kinds = [e["event_type"] for e in store.events]
    assert kinds == [USER_QUERY, TOOL_CALL, ASSISTANT_RESPONSE]

    fresh = MemoryManager(store, sid, "SYS", 1000, count)
    assert fresh.restore_from_long_term(1) == 2
    assert [m["role"] for m in fresh.short_term.messages()] == ["system", "user", "assistant"]
