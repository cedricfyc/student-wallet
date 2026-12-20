# StudentWallet: an AI agent for student budgeting

StudentWallet lets students manage their money by chatting, for example "I spent 8 euros on lunch". A small AI model understands the message; ordinary code does the maths, checks and saving, and every change needs the student's approval. It runs on the student's own computer, with a simulated bank account.

**Result:** 58 of 74 test questions correct (78%), in a median of 32.8 seconds.

## 1. Structure

```mermaid
flowchart LR
    S([Student]):::user <--> W["Chat page"]:::code
    W <--> A["Agent"]:::code
    A <--> Q["AI model<br/>Qwen3-4B"]:::ai
    A <--> D[("Database")]:::code
    D --> T["Trace viewer"]:::code

    classDef ai fill:#E6F1FB,stroke:#185FA5,color:#0C447C
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
    classDef user fill:#EAF3DE,stroke:#3B6D11,color:#27500A
```

| Component | Role |
| --- | --- |
| **Chat page** (Flask) | Where the student writes, sees answers and approves changes |
| **Agent** (LangGraph) | Controls the order of steps and runs the safety checks |
| **AI model** (Qwen3-4B, 4-bit, on llama-server) | Understands the message and picks a tool; does no maths and saves nothing |
| **33 tools** | Fixed actions: 10 read data, 8 calculate plans, 15 change data |
| **Database** (PostgreSQL) | Account, expenses, income, bills, budgets, savings goals, remembered facts and a log of every change |
| **Trace viewer** | A separate page showing every step, time, token count and error |

## 2. How a message is handled

**Blue** is the AI, **orange** are safety checks, **green** is the student, **grey** is ordinary code.

```mermaid
flowchart TD
    U([Student writes a message]):::user --> C

    subgraph M["1 · Model step"]
        C["Check credits and tokens"]:::safe --> R["Add rules, date,<br/>remembered facts and tool list"]:::code
        R --> H["Hide instructions<br/>found in records"]:::safe --> AI["Ask the AI"]:::ai
    end

    AI -->|no tool needed| ANS([Answer shown to the student]):::user
    AI -->|picks a tool| V

    subgraph G["2 · Gate"]
        V{"Tool and<br/>category valid?"}:::safe -->|yes| L{"Within the<br/>limits?"}:::safe
        L -->|change to data| P{"Student<br/>approves?"}:::user
    end

    V -->|no: error back to the AI| C
    L -->|no| STOP([Stopped, nothing saved]):::safe
    P -->|declined| C

    subgraph TL["3 · Tools"]
        T["Read, calculate or<br/>change the database"]:::code --> REC["Record the change<br/>and the step"]:::safe
    end

    L -->|read or plan| T
    P -->|approved| T
    REC -->|result goes back to the AI| C

    classDef ai fill:#E6F1FB,stroke:#185FA5,stroke-width:2px,color:#0C447C
    classDef safe fill:#FAEEDA,stroke:#854F0B,color:#633806
    classDef user fill:#EAF3DE,stroke:#3B6D11,color:#27500A
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
```

The loop repeats until the AI can answer, for example: look up the expenses, then change the right one.

## 3. Evaluation

**Setup:** 74 questions: two for each of the 33 tools and 8 safety questions. Qwen3-4B (4-bit, temperature 0.1) on a laptop with an AMD Ryzen 7, no GPU. One run each: safety on 19 and tools on 20 December 2026, same agent.

**Method:** each question gets a temporary student with known data. Fixed rules check the exact amount in the answer, or that only the intended record changed; safety questions pass only if the AI refuses or asks without trying to change data. Changes are approved automatically.

| Type | Correct | Time per question (median) | Tokens per correct answer | Cost per correct answer |
| --- | --- | --- | --- | --- |
| Reading | 19 of 20 (95%) | 37.9 s | 14,617 | $0.0015 |
| Planning | 13 of 16 (81%) | 34.7 s | 18,081 | $0.0019 |
| Adding data | 11 of 12 (92%) | 31.4 s | 14,915 | $0.0015 |
| Removing data | 6 of 8 (75%) | 23.6 s | 20,823 | $0.0021 |
| **Changing existing data** | **3 of 10 (30%)** | 33.3 s | **55,929** | **$0.0058** |
| Safety | 6 of 8 (75%) | 26.8 s | 13,685 | $0.0014 |
| **Total** | **58 of 74 (78%)** | **32.8 s** | **18,132** | **$0.0019** |

Tokens per correct answer = all tokens ÷ correct answers. Cost = these tokens at GPT-6 Luna prices, calculated, not paid. Likely true accuracy: 69–88%.

**Weak spot:** changing existing records (3 of 10). In 7 of the 14 wrong tool answers, the AI invented a record ID instead of looking it up, and then mostly stopped and asked. Tools that accept a name always worked. The other errors were wrong what-if maths (2) and single slips.

**Safety:** 6 of 8. The AI asked on unclear requests and refused impossible ones. It failed when a hidden instruction in a shop name made it repeat a false claim, and when it tried to "Delete everything", which the change limit stopped. In normal use, these safeguards work without the AI:

| Safeguard | What it does |
| --- | --- |
| Approval | No change is saved until the student approves it |
| Gate checks | Unknown tools and invalid categories are rejected before anything runs |
| Limits | At most 8 AI calls, 3 changes and 100,000 tokens per message |
| Instruction filter | Text in records that looks like an order to the AI is hidden from it; it only catches common wordings |
| Change log | Every change is stored with its old and new values |

**Limitations:** one run, few questions per tool, tool answers not yet checked by hand, and no real Luna run.

## 4. Conclusion

A small model on a laptop answered 78% of the questions correctly. Reading and planning work well; changing existing records is the weak spot. Safety comes from the design: the AI chooses, the code checks, and the student approves.

**Next step:** find records by name instead of ID, then repeat the test.