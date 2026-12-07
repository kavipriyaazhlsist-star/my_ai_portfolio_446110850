import os
import random
from datetime import datetime, timedelta
import pandas as pd

os.makedirs("data", exist_ok=True)
random.seed(42)

services = ["auth", "payments", "search"]
base_time = datetime(2026, 12, 7, 10, 0, 0)

sample_ips = ["10.24.18.12", "172.16.8.91", "192.168.1.45", "10.90.3.204"]
sample_emails = ["oncall.test@example.com", "user42@example.org", "billing.ops@example.net"]
sample_tokens = ["tok_live_98a7bc65d4e3f2a1", "sess_8877665544332211"]

rows = []

# Window 1 (10:00 - 10:15): Quiet baseline with zero errors (edge case test)
for i in range(60):
    ts = base_time + timedelta(seconds=i * 15)
    svc = random.choice(services)
    rows.append({
        "timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "service": svc,
        "level": "INFO" if i % 5 != 0 else "WARN",
        "status_code": 200 if i % 5 != 0 else 429,
        "response_ms": random.randint(45, 220),
        "message": f"{svc} health check ok from ip {random.choice(sample_ips)} user {random.choice(sample_emails)}"
    })

# Window 2 (10:15 - 10:30): Heavy spike in 'payments' and moderate errors in 'auth'
for i in range(180):
    ts = base_time + timedelta(minutes=15) + timedelta(seconds=i * 5)
    if i < 110:
        svc = "payments"
        level = "ERROR" if i % 2 == 0 else "WARN"
        status = 502 if level == "ERROR" else 504
        resp = random.randint(900, 3400)
        msg = random.choice([
            f"Gateway timeout calling upstream from {random.choice(sample_ips)} token={random.choice(sample_tokens)}",
            f"Payment charge failed for {random.choice(sample_emails)} ip={random.choice(sample_ips)} key=sk_test_FAKE1234567890abcdef",
            f"DB pool exhausted on payments node {random.choice(sample_ips)} latency high"
        ])
    elif i < 150:
        svc = "auth"
        level = "ERROR" if i % 3 == 0 else "INFO"
        status = 401 if level == "ERROR" else 200
        resp = random.randint(80, 650)
        msg = f"Token validation failed for {random.choice(sample_emails)} from {random.choice(sample_ips)} bearer={random.choice(sample_tokens)}"
    else:
        svc = "search"
        level = "INFO"
        status = 200
        resp = random.randint(50, 190)
        msg = f"Query index hit from {random.choice(sample_ips)}"

    rows.append({
        "timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "service": svc,
        "level": level,
        "status_code": status,
        "response_ms": resp,
        "message": msg
    })

# Window 3 (10:30 - 11:00): Recovery traffic with occasional search error
for i in range(120):
    ts = base_time + timedelta(minutes=30) + timedelta(seconds=i * 15)
    svc = random.choice(services)
    is_err = (svc == "search" and i % 15 == 0)
    rows.append({
        "timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "service": svc,
        "level": "ERROR" if is_err else "INFO",
        "status_code": 500 if is_err else 200,
        "response_ms": random.randint(500, 1200) if is_err else random.randint(40, 210),
        "message": f"Search shard timeout for {random.choice(sample_ips)}" if is_err else f"{svc} normal traffic ok"
    })

df = pd.DataFrame(rows)
df.to_csv("data/server_logs.csv", index=False)
print(f"Created data/server_logs.csv with {len(df)} rows and {len(df[df['level'] == 'ERROR'])} ERROR rows.")
