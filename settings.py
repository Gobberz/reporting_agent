from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
REPORT_DIR = ROOT / "reports"

USER_MONTHS_PATH = DATA_DIR / "synthetic_user_months.csv"
MONTHLY_METRICS_PATH = DATA_DIR / "monthly_metrics.csv"
REPORT_PATH = REPORT_DIR / "final_report.md"
GENERATION_METADATA_PATH = DATA_DIR / "generation_metadata.json"

MONTHS = list(range(1, 13))
USER_COUNT = 1_000

PLANS = {
    "basic": 10.0,
    "plus": 20.0,
    "premium": 35.0,
}

USER_MONTH_FIELDNAMES = [
    "user_id",
    "month",
    "plan",
    "monthly_price",
    "payment_status",
    "amount_paid",
    "is_active",
]

METRICS_FIELDNAMES = [
    "month",
    "active_users",
    "paid_users",
    "churned_users",
    "monthly_revenue",
    "churn_rate",
    "arpu",
]
