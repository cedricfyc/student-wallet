# Simulated Bank (PostgreSQL)

StudentWallet does not connect to a real bank. Instead, it uses a **simulated bank**: a
PostgreSQL database that plays the role of the student's bank account. It stores the balance,
expenses, income, bills, budgets and savings goals.

**The idea in one sentence:** the AI only decides *what* to do; the database decides *how much
money there is*.

For example, when the student writes "I spent 8 euros on lunch":
1. The AI understands the message and picks the tool `add_expense`.
2. The student approves.
3. Python code saves the expense in the database and lowers the balance.
4. The change is written to a log.

The AI never does the maths and never saves anything itself, so a mistake of the AI cannot
change the money without the student seeing and approving it.

## 1. Place in the system

```mermaid
flowchart LR
    AI["AI model<br/>chooses a tool"]:::ai --> T["Tool<br/>(read · plan · write)"]:::code
    T --> B["SimulatedBank<br/>checks + SQL"]:::safe
    B <--> D[("PostgreSQL")]:::code
    B --> L["Audit log<br/>old and new values"]:::safe

    classDef ai fill:#E6F1FB,stroke:#185FA5,color:#0C447C
    classDef safe fill:#FAEEDA,stroke:#854F0B,color:#633806
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
```

Of the 33 tools, 10 read data, 8 calculate plans and 15 change data. Every tool goes through the
bank layer; none of them touches the database directly.

## 2. Data model

The database has **11 tables**. Eight belong to the bank, three to the agent.

| Table | What it stores |
| --- | --- |
| `bank_accounts` | One account per student: currency and current balance |
| `bank_transactions` | Every expense and income: amount, category, merchant, date |
| `bank_recurring_expenses` | Regular bills: rent, insurance, subscriptions |
| `bank_recurring_income` | Regular income: salary, family support |
| `bank_expected_income` | Income still to arrive |
| `bank_budgets` | Spending limit per category and month |
| `bank_savings_goals` | Savings targets with amount and date |
| `bank_audit_events` | Every change to bank data, with old and new values |
| `agent_sessions` · `agent_events` · `agent_facts` | Chat sessions, every agent step, remembered facts |

## 3. Safeguards in the data layer

| Safeguard | How it works |
| --- | --- |
| **Own account only** | Every query is filtered by the student ID. The ID comes from the program's settings and is hidden from the AI, so the model cannot reach another student's account. |
| **Valid values only** | Database rules reject negative amounts, unknown transaction types and frequencies, and a second budget for the same category and month. |
| **Approval before changes** | 14 of the 15 tools that change data wait for the student's approval. The only exception marks a transaction as reviewed and moves no money. |
| **No lost history** | A removed transaction is marked as void with a reason, not deleted. |
| **Full change log** | Every change writes its old and new values to `bank_audit_events`. |
| **Safe concurrent edits** | Changes to money run inside a database transaction, and an existing record is locked while it is being changed or removed. |

## 4. Balance fix

**Problem:** in earlier versions, an expense was saved but the account balance did not go down.

**Fix:**
- Adding an expense lowers the balance, changing its amount corrects the balance by the
  difference, and removing it gives the money back.
- For databases created before the fix, `db/bank_schema.sql` subtracts the old expenses **once**
  and marks the account with `expenses_applied = TRUE`, so the correction never runs twice.

## 5. Testing

Three levels of tests were run: the group's data in pgAdmin, the balance fix, and the automated
test suite.

### 5.1 Group data (PostgreSQL 19 + pgAdmin 4, Windows)

The group's backup (`StudentWallet_backup.sql`) was loaded into a new database with the PSQL
Tool. All 11 tables were created with no errors. SQL checks in the Query Tool:

| Check | Result |
| --- | --- |
| Account and balance | 1 account, **2420.00 EUR** |
| Transactions | 8 (4 income, 4 expenses) |
| Spending vs. budget | Food **4.70 of 200 EUR**, entertainment **11.00 of 100 EUR** |
| Recurring items | 3 bills, 2 regular incomes |
| Agent log | 30 questions, 30 answers, 38 tool calls, 40 tool results |

Example:

```sql
SELECT category, SUM(amount) AS total_spent
FROM bank_transactions
WHERE tx_type = 'expense'
GROUP BY category ORDER BY total_spent DESC;
```

```text
   category    | total_spent
---------------+-------------
 housing       |      500.00
 entertainment |       11.00
 food          |        4.70
```

### 5.2 Balance fix on the group data

The new `bank_schema.sql` was run on the same database, then run a second time.

| Step | Balance | `expenses_applied` |
| --- | ---: | :---: |
| Before | 2420.00 | — |
| After the first run (old expenses: 500.00 + 11.00 + 3.50 + 1.20 = 515.70) | **1904.30** | true |
| After the second run | **1904.30** | true |

The old expenses were subtracted exactly once.

### 5.3 Automated test suite

`StudentWallet/tests/test_student_wallet.py` runs against a real, empty PostgreSQL database
with a scripted model, so no AI is needed and the results are repeatable. Each test creates its
own student. The suite was run on Google Colab, because Windows Smart App Control blocks one of
the required Python packages on the local laptop.

```bash
python -m unittest discover -s StudentWallet/tests -t . -v
```

**Result: 20 of 20 tests passed** (`Ran 20 tests in 3.369s — OK`).

Tests that cover the bank:

| Test | What it proves |
| --- | --- |
| Expense changes the balance | 1000 → add 5.10 → **994.90** → change to 20 → **980** → remove → **1000** |
| Balance on a past date | 50 EUR expense: **1000** the day before, **950** on the day |
| Old database corrected once | An old 30 EUR expense is subtracted once: **970**, even after two runs |
| Same bill not added twice | Adding "rent" when "Rent" exists is refused; the total stays **400** |
| Remove a bill by name | "Music" with two matches removes nothing; "Music Plus" removes the right one |
| Wrong expense ID | Returns the recent expenses to choose from; the balance does not change |

## 6. Summary

| Area | Result |
| --- | :---: |
| Group data loaded and checked in pgAdmin | ✅ |
| Balance fix: 2420.00 → 1904.30, applied once | ✅ |
| Automated tests | ✅ 20 / 20 |

The simulated bank keeps every amount in the database, limits each student to their own
account, logs every change, and now keeps the balance correct when expenses are added, changed
or removed.
