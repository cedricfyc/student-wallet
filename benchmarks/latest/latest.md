# StudentWallet benchmark

2026-12-19T07:27:20+01:00 · model: qwen at http://127.0.0.1:8080/v1

| Measure | Result |
|---|---|
| Correct | 3 of 3 (100.0%) |
| **Cost per correct answer** | **0.000180 EUR** |
| Total cost | 0.000541 EUR |
| Average cost per task | 0.000180 EUR |
| Tokens per correct answer | 13749 |
| Time per task, median / p95 | 31.9 s / 37.9 s |
| Model calls / tool calls per task | 2.0 / 1.0 |
| Valid tool calls | 100.0% |
| Stopped by a limit | 0.0% (T28 is meant to stop) |
| Correct: read | 3/3 |

Cost basis: ESTIMATED electricity, not measured: time x 65 W x 0.35 per kWh. Hardware cost is not included.

| Task | What | Correct | Seconds | Tokens | Tools used |
|---|---|---|---|---|---|
| T01 | Current balance | yes | 15.76 | 13603 | retrieve_account_balance |
| T02 | Today's expenses | yes | 31.94 | 13803 | retrieve_todays_expenses |
| T03 | This week's expenses | yes | 37.87 | 13840 | retrieve_weeks_expenses |

## Wrong answers

None.

Every step of every task is in `latest.json`.
