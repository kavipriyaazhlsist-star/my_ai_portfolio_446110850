# AI-35: Server Log Incident Summarizer

## Problem & Dataset Source
On-call engineers face large server log files during outages. This app analyzes `data/server_logs.csv` (360 synthetic rows with `timestamp`, `service`, `level`, `status_code`, `response_ms`, and `message`) to detect 15-minute error spikes, group recurring error messages, mask sensitive strings, and generate a structured incident report.

## AI Workflow & Prompts
1. **CSV Validation & Pandas Analytics:** Validates required columns, computes per-service 15-minute error counts and spikes, and groups similar `ERROR` patterns in Pandas.
2. **Pre-AI Masking & Cap:** Masks IP addresses, emails, and tokens/keys via regex, tracks the masked count, and caps sent samples at 20 grouped lines.
3. **Groq Summarization:** Sends only aggregated metrics and capped masked lines to generate a fixed-template report with labeled hypotheses. All prompts are recorded in `prompts/prompts.md`.

## Model Used
- `openai/gpt-oss-20b` via Groq API (`GROQ_API_KEY` loaded from `st.secrets` or `.env`).

## Test Results
See `test-log.md` for all 10+ test cases (including no-error logs and fake API key masking) and pass/fail status.

## Prompt Improvement & Re-test
- **Change:** [Add 1 line describing your prompt edit]
- **Re-test:** [Add 2 honest lines on whether it improved]

## Responsible AI Checks
- Likely root causes are labeled as hypotheses rather than confirmed facts.
- Counts of regex-masked sensitive values are displayed before report generation.
- No real personal or confidential data is included in the repository.

## Live App Link
- [Add your Streamlit Community Cloud URL here]
