from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from studentwallet.agent import create_agent
from studentwallet.config import Settings
from studentwallet.tools.registry import ToolKind, agent_tool, render_compact
from studentwallet.xml_parser import parse_tool_calls

SPENT = []


@agent_tool(ToolKind.READ)
def get_total() -> str:
    """Return the total spent so far.

    Args:
    """
    return f"total={sum(SPENT):.2f}"


@agent_tool(ToolKind.WRITE, confirm=True)
def add_expense(amount: float, description: str) -> str:
    """Record an expense.

    Args:
        amount: Amount spent.
        description: What it was for.
    """
    SPENT.append(amount)
    return f"saved {amount} {description}"


def make(messages, confirm, **over):
    settings = Settings(student_id="s1", **over)
    model = GenericFakeChatModel(messages=iter([AIMessage(m) for m in messages]))
    return create_agent(settings, model=model, tools=[get_total, add_expense], confirm=confirm)


CALL = '<function name="add_expense"><param name="amount">12.50</param>' \
       '<param name="description">lunch</param></function>'


def test_parser():
    r = parse_tool_calls('<think>x</think>' + CALL + '<function name="get_total"/>')
    assert [c["name"] for c in r.calls] == ["add_expense", "get_total"]
    assert r.calls[0]["args"] == {"amount": 12.5, "description": "lunch"}
    assert not r.errors and r.text == ""


def test_prompt_rendering():
    text = render_compact([get_total, add_expense])
    assert "add_expense(amount:number, description:string) [write, cost 5, needs user OK]" in text


def test_approved_write():
    SPENT.clear()
    agent = make([CALL, "Saved your lunch."], confirm=lambda req: True)
    reply = agent.ask("I spent 12.50 on lunch")
    assert SPENT == [12.5]
    assert reply.text == "Saved your lunch." and reply.stop_reason == "answered"
    assert reply.tools_used == ["add_expense"]
    assert reply.budget["turn"] == 1 + 5 + 1 and reply.budget["writes"] == 1


def test_declined_write():
    SPENT.clear()
    agent = make([CALL, "OK, not saved."], confirm=lambda req: False)
    reply = agent.ask("I spent 12.50 on lunch")
    assert SPENT == [] and reply.tools_used == [] and reply.budget["turn"] == 2


def test_budget_stop():
    SPENT.clear()
    agent = make([CALL, "never reached"], confirm=lambda req: True, turn_budget=3)
    reply = agent.ask("I spent 12.50 on lunch")
    assert SPENT == [] and reply.stop_reason == "budget"


def test_format_error_retries():
    agent = make(['<function>oops</function>', "Sorry, answer."], confirm=lambda req: True)
    assert agent.ask("hi").text == "Sorry, answer."
