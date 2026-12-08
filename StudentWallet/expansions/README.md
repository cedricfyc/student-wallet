# Agent memory: short-term (context window) and long-term (PostgreSQL).

## SHORT-TERM MEMORY  (class ShortTermMemory)
The list of chat messages that is sent to the model on every call. It is
limited by a token budget; when it overflows, the OLDEST WHOLE TURNS are
dropped (a turn = a user query plus everything the agent did to answer it).
The system prompt is always kept.

## LONG-TERM MEMORY  (class EventStore and its implementations)
An append-only log in PostgreSQL (table `agent_events`) of everything
that happens: user queries, raw model outputs, every tool call, every tool
result, final responses and the budget status. Nothing is ever deleted.
On start-up, if allowed, the last few user/assistant exchanges are
loaded back into short-term memory so the agent remembers earlier chats.

**Note**: `MemoryManager` is the single object the graph talks to: one `record_*` call
both logs to long-term storage AND updates the context window when needed.
