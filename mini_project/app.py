import os
import re
import pandas as pd
import streamlit as st
from groq import Groq

st.set_page_config(page_title="AI-35: Server Log Incident Summarizer", layout="wide")

MODEL_NAME = "openai/gpt-oss-20b"
REQUIRED_COLUMNS = ["timestamp", "service", "level", "status_code", "response_ms", "message"]

INCIDENT_SYSTEM_PROMPT = """You are an on-call incident triage assistant.
You receive ONLY pre-aggregated error statistics and up to 20 masked, grouped error lines.
Follow these strict rules:
1. Do NOT invent metrics, counts, or timestamps not present in the provided summary.
2. Clearly state what happened, when, which service(s) were affected, and user/latency impact.
3. Every possible cause MUST be explicitly labeled as a [HYPOTHESIS] (never presented as a proven fact).
4. Format your response using this exact Markdown template:

## Incident Summary
- **What Happened:** ...
- **When:** ...
- **Affected Services:** ...
- **Impact:** ...

## Likely Causes (Hypotheses)
- **[HYPOTHESIS 1]:** ...
- **[HYPOTHESIS 2]:** ...

## Immediate On-Call Actions
1. ...
2. ...
"""


def get_api_key() -> str | None:
    try:
        if "GROQ_API_KEY" in st.secrets and st.secrets["GROQ_API_KEY"]:
            key = str(st.secrets["GROQ_API_KEY"]).strip()
            if key and not key.startswith("gsk_paste_your"):
                return key
    except Exception:
        pass
    env_key = os.getenv("GROQ_API_KEY")
    if env_key and not env_key.strip().startswith("your_groq"):
        return env_key.strip()
    return None


def validate_and_prepare_df(df: pd.DataFrame) -> tuple[bool, str, pd.DataFrame]:
    if df is None or df.empty:
        return False, "The uploaded CSV file is empty.", pd.DataFrame()

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        return False, f"Missing required columns: {', '.join(missing)}", pd.DataFrame()

    cleaned = df.copy()
    cleaned["timestamp_dt"] = pd.to_datetime(cleaned["timestamp"], errors="coerce")
    if cleaned["timestamp_dt"].isna().all():
        return False, "Could not parse any valid timestamps in the 'timestamp' column.", pd.DataFrame()

    cleaned["level"] = cleaned["level"].astype(str).str.strip().str.upper()
    cleaned["service"] = cleaned["service"].astype(str).str.strip()
    cleaned["response_ms"] = pd.to_numeric(cleaned["response_ms"], errors="coerce").fillna(0)
    cleaned["message"] = cleaned["message"].astype(str)
    return True, "", cleaned


def compute_spikes_and_groups(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    errors_df = df[df["level"] == "ERROR"].copy()
    if errors_df.empty:
        empty_bucket = pd.DataFrame(columns=["window_start", "service", "error_count", "is_spike"])
        empty_groups = pd.DataFrame(columns=["service", "status_code", "normalized_pattern", "occurrences", "avg_response_ms"])
        return errors_df, empty_bucket, empty_groups

    errors_df["window_start"] = errors_df["timestamp_dt"].dt.floor("15min")

    bucket_counts = (
        errors_df.groupby(["window_start", "service"], as_index=False)
        .size()
        .rename(columns={"size": "error_count"})
    )

    stats = bucket_counts.groupby("service")["error_count"].agg(["mean", "std"]).reset_index()
    stats["std"] = stats["std"].fillna(0)
    stats["threshold"] = (stats["mean"] + 1.5 * stats["std"]).apply(lambda x: max(3.0, round(x, 2)))

    bucket_counts = bucket_counts.merge(stats[["service", "threshold"]], on="service", how="left")
    bucket_counts["is_spike"] = bucket_counts["error_count"] >= bucket_counts["threshold"]

    def normalize_msg(text: str) -> str:
        t = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<IP>", text)
        t = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<EMAIL>", t)
        t = re.sub(
            r"\b(?:sk_[A-Za-z0-9_]+|gsk_[A-Za-z0-9_]+|tok_[A-Za-z0-9_]+|sess_[A-Za-z0-9_]+|Bearer\s+[A-Za-z0-9._-]+)\b",
            "<TOKEN>",
            t,
            flags=re.IGNORECASE,
        )
        t = re.sub(r"\b\d+\b", "<NUM>", t)
        return t.strip()

    errors_df["normalized_pattern"] = errors_df["message"].apply(normalize_msg)
    grouped = (
        errors_df.groupby(["service", "status_code", "normalized_pattern"], as_index=False)
        .agg(
            occurrences=("message", "count"),
            avg_response_ms=("response_ms", "mean"),
        )
        .sort_values("occurrences", ascending=False)
    )
    grouped["avg_response_ms"] = grouped["avg_response_ms"].round(1)

    return errors_df, bucket_counts, grouped


def mask_sensitive_text(text: str) -> tuple[str, int]:
    masked_count = 0

    patterns = [
        r"\b(?:sk|gsk|tok|sess)_[A-Za-z0-9_-]{4,}\b",
        r"\bBearer\s+[A-Za-z0-9._-]{4,}\b",
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    ]

    result = text
    for pat in patterns:
        matches = re.findall(pat, result, flags=re.IGNORECASE)
        masked_count += len(matches)
        result = re.sub(pat, "[REDACTED]", result, flags=re.IGNORECASE)

    return result, masked_count


def build_capped_sample_lines(grouped_df: pd.DataFrame, max_lines: int = 20) -> tuple[list[str], int]:
    total_masked = 0
    lines: list[str] = []
    for _, row in grouped_df.head(max_lines).iterrows():
        raw_line = (
            f"[{row['service']} | HTTP {row['status_code']} | count={row['occurrences']} | "
            f"avg_ms={row['avg_response_ms']}] {row['normalized_pattern']}"
        )
        safe_line, count_masked = mask_sensitive_text(raw_line)
        total_masked += count_masked
        lines.append(safe_line[:240])
    return lines[:max_lines], total_masked


def generate_incident_report(
    api_key: str,
    user_focus: str,
    total_rows: int,
    total_errors: int,
    spikes_df: pd.DataFrame,
    capped_lines: list[str],
) -> tuple[bool, str]:
    try:
        client = Groq(api_key=api_key)
        spike_summary = (
            spikes_df[spikes_df["is_spike"]]
            .to_dict(orient="records")
            if not spikes_df.empty
            else []
        )
        user_payload = (
            f"Analyst focus note: {user_focus.strip() or 'General incident summary'}\n"
            f"Total log rows analyzed (Pandas): {total_rows}\n"
            f"Total ERROR rows (Pandas): {total_errors}\n"
            f"Detected 15-min spikes (Pandas): {spike_summary}\n"
            f"Grouped error samples (max 20 lines, pre-masked):\n" + "\n".join(f"- {l}" for l in capped_lines)
        )
        completion = client.chat.completions.create(
            model=MODEL_NAME,
            temperature=0.2,
            messages=[
                {"role": "system", "content": INCIDENT_SYSTEM_PROMPT},
                {"role": "user", "content": user_payload},
            ],
        )
        content = completion.choices[0].message.content if completion.choices else ""
        if not content or not content.strip():
            return False, "Groq returned an empty response. Please try again."
        return True, content.strip()
    except Exception as exc:
        return False, f"Groq API error: {exc}"


# --- UI ---
st.title("Server Log Incident Summarizer (AI-35)")
st.caption("Pandas spike detection + regex PII/secret masking + Groq API incident report")

api_key = get_api_key()
if not api_key:
    st.warning("GROQ_API_KEY not configured yet. Open .streamlit/secrets.toml and paste your real gsk_... key.")

use_sample = st.checkbox("Use default dataset (data/server_logs.csv)", value=os.path.exists("data/server_logs.csv"))
uploaded_file = st.file_uploader("Or upload server_logs.csv", type=["csv"])

raw_df = None
if uploaded_file is not None:
    try:
        raw_df = pd.read_csv(uploaded_file)
    except Exception as exc:
        st.error(f"Could not read CSV file: {exc}")
        st.stop()
elif use_sample and os.path.exists("data/server_logs.csv"):
    raw_df = pd.read_csv("data/server_logs.csv")

if raw_df is None:
    st.info("Upload a valid server_logs.csv file or enable the default dataset checkbox to begin.")
    st.stop()

is_valid, err_msg, df = validate_and_prepare_df(raw_df)
if not is_valid:
    st.error(err_msg)
    st.stop()

st.subheader("1. Log Preview & Pandas Summary")
st.dataframe(df.drop(columns=["timestamp_dt"]).head(25), use_container_width=True)

errors_df, bucket_counts, grouped_df = compute_spikes_and_groups(df)
spikes_only = bucket_counts[bucket_counts["is_spike"]] if not bucket_counts.empty else pd.DataFrame()

c1, c2, c3 = st.columns(3)
c1.metric("Total Log Rows", len(df))
c2.metric("Total ERROR Rows", len(errors_df))
c3.metric("15-Min Spike Windows", len(spikes_only))

st.subheader("2. Error Timeline & Spike Markers (15-Minute Windows)")
if bucket_counts.empty:
    st.info("No ERROR rows found in this log dataset. No incident spike detected.")
else:
    pivot_errors = bucket_counts.pivot(index="window_start", columns="service", values="error_count").fillna(0)
    st.line_chart(pivot_errors)

    if not spikes_only.empty:
        st.warning("Spike windows detected:")
        st.dataframe(
            spikes_only[["window_start", "service", "error_count", "threshold"]].sort_values("window_start"),
            use_container_width=True,
        )
    else:
        st.info("Errors exist, but none crossed the spike threshold.")

st.subheader("3. Grouped ERROR Patterns & Pre-AI Masking")
capped_lines, masked_count = build_capped_sample_lines(grouped_df, max_lines=20)
st.info(f"Regex Masking Check: **{masked_count}** sensitive value(s) (IPs, emails, tokens/keys) masked before any API call. Capped at **{len(capped_lines)}** / 20 lines.")

if not grouped_df.empty:
    st.dataframe(grouped_df.head(20), use_container_width=True)

user_focus = st.text_input("Optional focus or question for the incident report", placeholder="e.g., Focus on payments timeouts and any auth failures")

if st.button("Generate Incident Report", type="primary"):
    if errors_df.empty:
        st.info("No errors detected in the uploaded logs—no incident report needed.")
    elif not api_key:
        st.error("Missing GROQ_API_KEY. Paste your gsk_... key in .streamlit/secrets.toml (local) or Streamlit Cloud App Secrets.")
    else:
        with st.spinner("Summarizing grouped error samples with Groq..."):
            ok, output_text = generate_incident_report(
                api_key=api_key,
                user_focus=user_focus,
                total_rows=len(df),
                total_errors=len(errors_df),
                spikes_df=bucket_counts,
                capped_lines=capped_lines,
            )
        if not ok:
            st.error(output_text)
        else:
            st.subheader("4. Incident Report Preview")
            st.markdown(output_text)
            st.download_button(
                label="Download Incident Report (.md)",
                data=output_text,
                file_name="incident_report.md",
                mime="text/markdown",
            )

st.divider()
st.caption("Responsible AI Note: Likely causes are hypotheses for engineering investigation, not confirmed facts. Sensitive patterns are masked before API calls.")
