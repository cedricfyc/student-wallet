# Bank Simulation, GUI and Trace Viewer

What our part does, how to run it, and how to test it.

| Part | What it is |
| :--- | :--- |
| **Bank simulation** | PostgreSQL database that stores the student's money: account, expenses, income, budgets |
| **GUI** | Chat web page where the student talks to the AI agent |
| **Trace viewer** | Web page that shows step by step what the agent did |

**Contents**

1. [How the GUI and trace viewer work](#1-how-the-gui-and-trace-viewer-work)
2. [Run them on Google Colab](#2-run-them-on-google-colab)
3. [Demo](#3-demo)
4. [Set up the database on your own computer](#4-set-up-the-database-on-your-own-computer)
5. [Automated tests](#5-automated-tests)

More about the database: [bank_simulation_README.md](bank_simulation_README.md).

---

## 1. How the GUI and trace viewer work

StudentWallet has two web pages, both built with **Flask**. They run as separate programs and share
the same PostgreSQL database.

**The idea in one sentence:** the GUI is where the student *talks to* the agent; the trace viewer is
where we *check* what the agent did.

| | GUI (`web_app/`) | Trace viewer (`trace_viewer/`) |
| :--- | :--- | :--- |
| **For whom** | The student | Developers and testers |
| **Purpose** | Chat, approve or decline changes | See every step behind an answer |
| **Address** | `http://127.0.0.1:5000` | `http://127.0.0.1:5001` |
| **Needs the AI model** | Yes | No, only the database |
| **Can change money** | Yes, after the student approves | No, it only shows data |

```mermaid
flowchart LR
    S([Student]) <-->|"chat, approve, decline"| G["GUI<br/>port 5000"]
    G <--> A["Agent"]
    A -->|"saves every step"| D[("PostgreSQL<br/>agent_events")]
    D -->|"reads every 3 s"| T["Trace viewer<br/>port 5001"]
    T --> V([Developer])
```

### The GUI

| Part of the page | What it shows |
| :--- | :--- |
| **Chat** | Questions and answers, with tools used, credits, model calls and writes |
| **Approval box** | The tool and the exact values the AI wants to save |
| **Action Budget** | Credits, model calls, writes and tokens used, compared with their limits |
| **Remembered Facts** | Facts kept for later chats; the student can add or delete them |
| **Registered Tools** | All 33 tools with type, cost and whether they need approval |
| **Recent Audit Events** | The latest recorded steps of this chat |

When the AI wants to change data, the agent pauses until the student decides:

| The student clicks | What happens |
| :--- | :--- |
| **Approve** | The tool runs and the change is saved |
| **Decline → Modify & Retry** | The student writes what is wrong; the AI's corrected change needs approval again |
| **Decline → Cancel Tool Call** | Nothing is saved |

### The trace viewer

The left side lists the chat sessions. The right side shows one card per question with its time,
credits, tokens and final status. Clicking a step opens its full data.

| Step | Meaning |
| :--- | :--- |
| **Model** | The AI asked for a tool or wrote an answer |
| **Tool call** | A tool was allowed to run, with its values |
| **Tool result** | What came back: data, a saved change, a cancellation or an error |
| **Answer** | The text shown to the student |
| **Totals** | Credits, model calls, writes and tokens for the question |
| **Error** | Something failed; shown in red |

**Why we need it:** the AI could write "Saved" without saving anything. The trace shows whether a
tool really ran and what it returned.

---

## 2. Run them on Google Colab

**Why Colab:** the chat needs an AI model and a GPU. Colab gives a free GPU and avoids a Windows
security block (Smart App Control blocks a Python package on some laptops). You only need a Google
account; nothing is installed on your computer.

### Step 1: Open the notebook

1. Open [StudentWallet_Run.ipynb in Colab](https://colab.research.google.com/github/cedricfyc/student-wallet/blob/hadera/StudentWallet_Run.ipynb).
2. Click **Runtime → Change runtime type → T4 GPU → Save**.

### Step 2: Start the GUI

1. Click the **Run** (play) button next to **Start StudentWallet**.
2. If Colab says "This notebook was not authored by Google", click **Run anyway**.
3. Wait 5–10 minutes. It installs PostgreSQL, downloads the AI model (2.5 GB) and starts the app.
4. Click **Open StudentWallet**. The chat page opens.

> **Note:** this database starts empty, with student `student1` and balance 0. Do not close the
> Colab tab, or everything is deleted.

### Step 3: Start the trace viewer

1. If the notebook already has a trace viewer cell, run it. Otherwise click **+ Code**, paste this
   and press **Run**:

   ```python
   start("trace_viewer",
         [sys.executable, "-m", "StudentWallet.trace_viewer"],
         "http://127.0.0.1:5001/", 60)
   output.serve_kernel_port_as_window(5001, anchor_text="Open Trace Viewer")
   ```

2. Click **Open Trace Viewer**.

### Running them without Colab

After the setup in the [main README](../README.md), run each command in its own terminal from the
repository root:

```bash
python -m StudentWallet.web_app         # GUI: http://127.0.0.1:5000
python -m StudentWallet.trace_viewer    # Trace viewer: http://127.0.0.1:5001
```

---

## 3. Demo

Start with an empty account (balance 0). Type the messages one by one, then compare with the trace
viewer.

| Type in the GUI | Then | Balance (EUR) | Trace viewer |
| :--- | :--- | ---: | :--- |
| What is my balance? | — | 0.00 | Model → Tool call → Tool result → Model → Answer → Totals |
| I received 800 euros from my parents today | **Approve** | 800.00 | Same steps, **1 write** |
| I spent 4.50 on coffee today | **Approve** | 795.50 | Same steps, **1 write** |
| I spent 20 euros on books | **Decline**, then **Cancel Tool Call** | 795.50 | **No Tool call step**, `"status": "cancelled"`, **0 writes** |

The last row matters most: without approval the tool never runs, so the balance stays the same.

---

## 4. Set up the database on your own computer

**Why:** the program keeps all money data in PostgreSQL. pgAdmin is the program we use to look
inside the database. This part is not needed for the Colab demo.

### Step 1: Install PostgreSQL and pgAdmin

1. Go to <https://www.postgresql.org/download/windows/>.
2. Click the EDB installer and download **PostgreSQL 19** for Windows. The group's data was saved
   with version 19.
3. Keep all boxes checked: PostgreSQL Server, pgAdmin 4, Command Line Tools.
4. Choose a password and write it down. Avoid `@`, `:` and `/`, because they break the connection
   link.
5. Keep port **5432**.
6. When Stack Builder opens at the end, click **Cancel**. It is not needed.

### Step 2: Download the project

1. Go to the [hadera branch on GitHub](https://github.com/cedricfyc/student-wallet/tree/hadera).
2. Click **Code → Download ZIP**.
3. Right-click the ZIP in Downloads and choose **Extract All → Extract**.

### Step 3: Create the database

1. Open pgAdmin 4, click **Servers → PostgreSQL 19** and type your password.
2. Right-click **Databases → Create → Database**, name it `student_wallet` and click **Save**.

### Step 4: Load the group's data

This adds the test student "Ced": 1 account, 8 transactions, budgets and bills.

1. Right-click `student_wallet` → **PSQL Tool**.
2. Type this on one line with your own path, using `/` and not `\`, then press Enter:

   ```text
   \i 'C:/Users/YOUR_NAME/Downloads/student-wallet-hadera/student-wallet-hadera/StudentWallet_backup.sql'
   ```

3. Many lines appear (`CREATE TABLE`, `COPY`...). If there is no `ERROR`, it worked.
4. Right-click `student_wallet` → **Refresh**. You should see **Tables (11)**.

### Step 5: Check the data

Right-click `student_wallet` → **Query Tool**, paste this and press **Run**:

```sql
SELECT student_id, balance FROM public.bank_accounts;
```

Expected: `Ced | 2420.00`

### Step 6: Test the balance fix

**Why:** old versions saved expenses but did not lower the balance. The new file corrects this, and
only once.

1. In the Query Tool, click the folder icon (**Open File**).
2. Open `StudentWallet/db/bank_schema.sql` and press **Run**. Lines saying "already exists,
   skipping" are normal.
3. Run this query:

   ```sql
   SELECT balance, expenses_applied FROM public.bank_accounts;
   ```

   Expected: `1904.30 | true` (2420.00 minus 515.70 of old expenses)

4. Run the file a second time. The balance stays **1904.30**, so the fix runs only once.

---

## 5. Automated tests

20 tests check the bank and the agent without the AI model.

1. Go to <https://colab.research.google.com> and click **New notebook**.
2. Paste this in the first cell and press **Run**:

   ```text
   !apt-get -qq install -y postgresql > /dev/null
   !service postgresql start
   !sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'test';" -c "CREATE DATABASE student_wallet_test;"
   !git clone -q -b hadera https://github.com/cedricfyc/student-wallet.git
   %cd student-wallet
   !pip -q install -r StudentWallet/requirements.txt
   !TEST_DATABASE_URL="postgresql://postgres:test@localhost:5432/student_wallet_test" python -m unittest discover -s StudentWallet/tests -t . -v
   ```

3. Wait 2–3 minutes. At the end you should see `Ran 20 tests ... OK`.

---

**Summary:** the database holds every amount, the GUI gives the student control over every change,
and the trace viewer makes the agent's steps visible.
