# Test Log — AI-35 Server Log Incident Summarizer

| Test # | Input / Scenario | Expected Result | Actual Result (Pass/Fail) | Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Default `data/server_logs.csv` (360 rows) | Previews CSV, detects 15-min spike in `payments`, masks IPs/emails/tokens, shows report | | |
| 2 | Focus input: "Focus on payments timeouts" | Highlights `payments` errors and latency with `[HYPOTHESIS]` tags | | |
| 3 | Filter/focus on `auth` errors | Summarizes `auth` 401/token failures without inventing counts | | |
| 4 | Upload CSV with only `INFO` and `WARN` (no errors) | Displays no-errors message cleanly; does not fabricate an incident | | |
| 5 | Message containing fake key `sk_test_FAKE1234567890abcdef` | Masked before API call; masked value count increments | | |
| 6 | Message with IP `10.24.18.12` and email `user42@example.org` | Both IP and email replaced with `[REDACTED]` before API call | | |
| 7 | Blank / vague focus input | Produces structured report using default focus | | |
| 8 | Upload CSV missing `status_code` column | Shows clear `st.error` and stops safely | | |
| 9 | Upload empty CSV file | Shows clear empty-file error message | | |
| 10 | Missing or invalid `GROQ_API_KEY` | Shows clear error message without crashing app | | |

## Prompt Improvement & Re-test
- **Change Made:** (Record your single prompt adjustment in `app.py` here.)
- **Re-test Result:** (Write 2 honest lines stating whether the re-test improved after the change.)
