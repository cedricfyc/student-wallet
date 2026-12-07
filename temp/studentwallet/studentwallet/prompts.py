"""System prompt construction.

The prompt is kept SHORT on purpose: a 1B model follows a few clear rules far
better than a long essay, and every token here is paid on every model call.

If your fine-tune was trained with a particular system prompt or tool-list
format, replace SYSTEM_PROMPT_TEMPLATE / the tool rendering here. The
agent code does not care what the prompt looks like.
"""

from __future__ import annotations

from datetime import date

from studentwallet.config import Settings
from studentwallet.tools.registry import ToolRegistry

# The call format shown to the model. Must match what xml_parser.py can parse.
TOOL_CALL_EXAMPLE = """<tool_call>
<name>retrieve_todays_expenses</name>
<arguments>
<account_id>{account_id}</account_id>
</arguments>
</tool_call>"""

SYSTEM_PROMPT_TEMPLATE = """You are StudentWallet, a careful budgeting assistant for a student.
Today is {today}. Timezone: {timezone}. Default currency: {currency}. The student's account_id is {account_id}.

RULES
1. Never guess money amounts, balances or dates. Get them with tools.
2. Only call a tool when you need it. Every action costs budget and the budget is limited.
3. Only change data (add/modify/remove/set/create) when the student clearly asked for it.
4. Tools marked "needs user OK" are confirmed by the student before they run.
5. After a <tool_response>, answer in plain, short language. Always mention currency and period.
6. If a tool returns an error, say so honestly. Do not invent results.
7. If you need no tool, just answer.

TO CALL A TOOL, reply with exactly this format (arguments are XML elements):
{example}

TOOLS (name(argument:type) [kind, cost]: description; a "?" means optional):
{tools}
"""


def build_system_prompt(
    registry: ToolRegistry,
    settings: Settings,
    today: date | None = None,
) -> str:
    """Fill the template with today's date, student defaults and the tool list."""
    return SYSTEM_PROMPT_TEMPLATE.format(
        today=(today or date.today()).isoformat(),
        timezone=settings.timezone,
        currency=settings.currency,
        account_id=settings.account_id,
        example=TOOL_CALL_EXAMPLE.format(account_id=settings.account_id),
        tools=registry.render_compact(),
    )
