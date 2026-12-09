"""StudentWallet - a budget-manager agent for students.

Quick map of the package (read README.md for the long version):

    config.py      Settings loaded from environment variables
    budget_obsolete.py      AgentBudget: limits what the *agent* is allowed to do
    xml_parser.py  Turns the model's raw text into structured tool calls
    prompts.py     Builds the system prompt (rules + tool list)
    llm.py         Wrapper around the local GGUF model (llama-cpp-python)
    memory.py      Short-term (context window) + long-term (PostgreSQL) memory
    database.py    Thin PostgreSQL helper used by memory and by the tools
    tools/         The 26 tools the agent can call (YOU implement the bodies)
    graph.py       The LangGraph state machine (model -> tools -> model -> ...)
    agent.py       Wires everything together; exposes StudentWalletAgent.ask()
    cli.py         Command-line interface
"""

__version__ = "0.1.0"
