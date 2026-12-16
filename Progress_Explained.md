# To Be Done

- Trace-viewer page that launches with agent (OpenAI API like)
- 30 test cases: cost per correct answer
- Troubleshoot and repair
- Planning tools have to be tested

# Troubleshooting Log

## 12.12.2026

EVERYTHING RESOLVED here

- tool arguments not showing after updated to correct ones from empty args
- tool accuracy could be improved
- more transparency when tool calling
- checkpoints in postgresql are useless writes
- give examples of tool calling in system prompt
- revise the xml parser (gemini neon)
- formalised category for expenses
- is bind_tools being used for llm?

{
  "content": "<function name=\"add_expense\">\n  <amount>0.60</amount>\n  <category>Food</category>\n  <description>Croissant from Lidl</description>\n  <occurred_on>2026-12-12</occurred_on>\n</function>",
  "outcome": "tool_calls"
}
failed


{
  "args": {},
  "name": "add_expense"
}

{
  "name": "add_expense",
  "content": "Error: ToolInvocationError(\"Error invoking tool 'add_expense' with kwargs {} with error:\\n amount: Field required\\ncategory: Field required\\n Please fix the error and try again.\")\n Please fix your mistakes."
}


---

---

---


## 13.12.2026

The tasks left are as follows:
- Test planning tools, troubleshoot and correct any incorrect code
- Expenses are not applied on account
    - Agent calls tools correctly, but tools do not remove money
    - Check postgresql operations
- Hard token and call limits
- Trace viewer, partially implemented, but PostgreSQL cannot be used directly as trace viewer, have a separate flask/web app in order to run the trace viewer. 
- Cost per correct answer on 30 tasks.

**Note**: 
An agent trace viewer is a tool that visualizes the step-by-step execution record of an AI agent — its LLM calls, tool invocations, decisions, and errors — so developers can debug unpredictable behavior. ⁠

What it shows: A trace contains spans (individual operations like model calls or tool use) arranged in a timeline or directed graph, with inputs, outputs, latency, token counts, and errors at each step. ⁠
Why agents need them: Unlike simple HTTP requests, agents use non-deterministic reasoning loops; traces reveal why an agent chose a specific tool or path, not just what it returned. ⁠