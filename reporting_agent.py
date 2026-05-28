from __future__ import annotations

import csv
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from settings import (
    METRICS_FIELDNAMES,
    MONTHLY_METRICS_PATH,
    MONTHS,
    PLANS,
    REPORT_PATH,
    USER_COUNT,
    USER_MONTH_FIELDNAMES,
    USER_MONTHS_PATH,
)

REPORT_PROMPTS = {
    "system": (
        "You are a careful reporting agent for a subscription fintech company. "
        "Use deterministic calculations as source of truth. Do not invent metrics."
    ),
    "data_intake": (
        "Read the user-month CSV from the data folder as the only input dataset. "
        "If the file is missing or malformed, stop before writing business conclusions."
    ),
    "trend_analysis": (
        "Given monthly revenue, churn, active users and ARPU, identify trend direction, "
        "peaks, troughs, anomalies and business implications in concise language."
    ),
    "business_interpretation": (
        "Generate business interpretation only from calculated metrics: revenue movement, "
        "active user loss, churn peaks, payment failure gaps, ARPU change and failed checks."
    ),
    "guardrails": (
        "Before writing the report, verify row counts, valid statuses, revenue formulas, "
        "churn definitions, monotonic active users and duplicate user-month rows."
    ),
}


@dataclass(frozen=True)
class QualityCheck:
    name: str
    passed: bool
    details: str


def as_bool(value: object) -> bool:
    return str(value).lower() == "true"


def as_float(value: object) -> float:
    return float(value)


def calculate_monthly_metrics(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    metrics = []
    active_by_month: dict[int, set[str]] = {}

    for month in MONTHS:
        month_rows = [row for row in rows if int(row["month"]) == month]
        active_users = {str(row["user_id"]) for row in month_rows if as_bool(row["is_active"])}
        active_by_month[month] = active_users

        paid_users = sum(1 for row in month_rows if row["payment_status"] == "paid")
        monthly_revenue = sum(as_float(row["amount_paid"]) for row in month_rows)

        if month == 1:
            churned_users = 0
            churn_rate = 0.0
        else:
            previous_active = active_by_month[month - 1]
            churned_users = len(previous_active - active_users)
            churn_rate = churned_users / len(previous_active) if previous_active else 0.0

        arpu = monthly_revenue / len(active_users) if active_users else 0.0

        metrics.append(
            {
                "month": month,
                "active_users": len(active_users),
                "paid_users": paid_users,
                "churned_users": churned_users,
                "monthly_revenue": round(monthly_revenue, 2),
                "churn_rate": round(churn_rate, 4),
                "arpu": round(arpu, 2),
            }
        )

    return metrics


def run_quality_checks(
    rows: list[dict[str, object]],
    metrics: list[dict[str, object]],
) -> list[QualityCheck]:
    checks: list[QualityCheck] = []

    expected_rows = USER_COUNT * len(MONTHS)
    checks.append(
        QualityCheck(
            "Expected row count",
            len(rows) == expected_rows,
            f"{len(rows)} rows found, expected {expected_rows}.",
        )
    )

    unique_users = {str(row["user_id"]) for row in rows}
    checks.append(
        QualityCheck(
            "Expected unique users",
            len(unique_users) == USER_COUNT,
            f"{len(unique_users)} unique users found, expected {USER_COUNT}.",
        )
    )

    month_values = {int(row["month"]) for row in rows}
    checks.append(
        QualityCheck(
            "Expected months",
            month_values == set(MONTHS),
            f"Months present: {sorted(month_values)}.",
        )
    )

    user_month_pairs = [(row["user_id"], row["month"]) for row in rows]
    checks.append(
        QualityCheck(
            "No duplicate user-month rows",
            len(user_month_pairs) == len(set(user_month_pairs)),
            f"{len(user_month_pairs) - len(set(user_month_pairs))} duplicate rows found.",
        )
    )

    invalid_statuses = sorted(
        {
            str(row["payment_status"])
            for row in rows
            if row["payment_status"] not in {"paid", "failed"}
        }
    )
    checks.append(
        QualityCheck(
            "Valid payment statuses",
            not invalid_statuses,
            f"Invalid statuses: {invalid_statuses or 'none'}.",
        )
    )

    invalid_plans = sorted({str(row["plan"]) for row in rows if row["plan"] not in PLANS})
    checks.append(
        QualityCheck(
            "Valid plans",
            not invalid_plans,
            f"Invalid plans: {invalid_plans or 'none'}.",
        )
    )

    bad_amount_rows = [
        row
        for row in rows
        if (
            row["payment_status"] == "paid"
            and as_float(row["amount_paid"]) != as_float(row["monthly_price"])
        )
        or (row["payment_status"] == "failed" and as_float(row["amount_paid"]) != 0.0)
    ]
    checks.append(
        QualityCheck(
            "Payment amount consistency",
            not bad_amount_rows,
            f"{len(bad_amount_rows)} rows have inconsistent amount_paid.",
        )
    )

    inactive_paid_rows = [
        row
        for row in rows
        if not as_bool(row["is_active"])
        and (row["payment_status"] == "paid" or as_float(row["amount_paid"]) > 0)
    ]
    checks.append(
        QualityCheck(
            "Inactive users do not pay",
            not inactive_paid_rows,
            f"{len(inactive_paid_rows)} inactive rows have paid status or positive revenue.",
        )
    )

    active_counts = [int(metric["active_users"]) for metric in metrics]
    checks.append(
        QualityCheck(
            "Active users are non-increasing",
            active_counts == sorted(active_counts, reverse=True),
            f"Active user counts by month: {active_counts}.",
        )
    )

    reactivation_violations = count_reactivation_violations(rows)
    checks.append(
        QualityCheck(
            "No reactivation after churn",
            reactivation_violations == 0,
            f"{reactivation_violations} users became active again after churn.",
        )
    )

    revenue_mismatches = []
    for metric in metrics:
        month = int(metric["month"])
        raw_revenue = round(
            sum(as_float(row["amount_paid"]) for row in rows if int(row["month"]) == month),
            2,
        )
        if raw_revenue != float(metric["monthly_revenue"]):
            revenue_mismatches.append(month)
    checks.append(
        QualityCheck(
            "Revenue aggregation matches raw data",
            not revenue_mismatches,
            f"Mismatched months: {revenue_mismatches or 'none'}.",
        )
    )

    return checks


def count_reactivation_violations(rows: list[dict[str, object]]) -> int:
    rows_by_user: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        rows_by_user.setdefault(str(row["user_id"]), []).append(row)

    violations = 0
    for user_rows in rows_by_user.values():
        user_rows.sort(key=lambda item: int(item["month"]))
        has_churned = False
        for row in user_rows:
            is_active = as_bool(row["is_active"])
            if has_churned and is_active:
                violations += 1
                break
            if not is_active:
                has_churned = True
    return violations


def format_currency(value: object) -> str:
    return f"${float(value):,.2f}"


def format_signed_currency(value: object) -> str:
    amount = float(value)
    sign = "-" if amount < 0 else "+"
    return f"{sign}${abs(amount):,.2f}"


def format_pct(value: object) -> str:
    return f"{float(value) * 100:.1f}%"


def format_signed_pct(value: object) -> str:
    return f"{float(value):+.1%}"


def format_month_list(months: list[int]) -> str:
    if len(months) == 1:
        return f"month {months[0]}"
    if len(months) == 2:
        return f"months {months[0]} and {months[1]}"
    return f"months {', '.join(str(month) for month in months[:-1])}, and {months[-1]}"


def pct_change(start: float, end: float) -> float:
    if start == 0:
        return 0.0
    return (end - start) / start


def describe_direction(start: float, end: float) -> str:
    change = pct_change(start, end)
    if change > 0.03:
        return "increased"
    if change < -0.03:
        return "decreased"
    return "remained broadly stable"


def payment_failure_rate(metric: dict[str, object]) -> float:
    active_users = int(metric["active_users"])
    if active_users == 0:
        return 0.0
    return (active_users - int(metric["paid_users"])) / active_users


def find_payment_failure_signal(metrics: list[dict[str, object]]) -> tuple[dict[str, object], float, bool]:
    failure_rates = [payment_failure_rate(metric) for metric in metrics]
    avg_failure_rate = statistics.mean(failure_rates)
    peak_failure_metric = max(metrics, key=payment_failure_rate)
    peak_failure_rate = payment_failure_rate(peak_failure_metric)
    is_spike = peak_failure_rate >= max(avg_failure_rate * 1.5, avg_failure_rate + 0.015, 0.03)
    return peak_failure_metric, avg_failure_rate, is_spike


def month_over_month_changes(metrics: list[dict[str, object]]) -> list[dict[str, object]]:
    changes = []
    for previous, current in zip(metrics, metrics[1:]):
        revenue_delta = float(current["monthly_revenue"]) - float(previous["monthly_revenue"])
        active_delta = int(current["active_users"]) - int(previous["active_users"])
        changes.append(
            {
                "from_month": int(previous["month"]),
                "to_month": int(current["month"]),
                "revenue_delta": revenue_delta,
                "revenue_delta_pct": pct_change(
                    float(previous["monthly_revenue"]),
                    float(current["monthly_revenue"]),
                ),
                "active_delta": active_delta,
                "churn_rate": float(current["churn_rate"]),
                "payment_failure_rate": payment_failure_rate(current),
            }
        )
    return changes


def build_revenue_trend_text(
    metrics: list[dict[str, object]],
    peak_revenue: dict[str, object],
    low_revenue: dict[str, object],
) -> str:
    changes = month_over_month_changes(metrics)
    steepest_drop = min(changes, key=lambda item: float(item["revenue_delta"]))
    largest_gain = max(changes, key=lambda item: float(item["revenue_delta"]))

    base = (
        f"Revenue peaked in month {peak_revenue['month']} at "
        f"{format_currency(peak_revenue['monthly_revenue'])} and reached its lowest point "
        f"in month {low_revenue['month']} at {format_currency(low_revenue['monthly_revenue'])}."
    )

    if steepest_drop["revenue_delta"] < 0:
        return (
            f"{base} The steepest month-over-month drop was from month "
            f"{steepest_drop['from_month']} to {steepest_drop['to_month']}: revenue changed by "
            f"{format_signed_currency(steepest_drop['revenue_delta'])} "
            f"({format_signed_pct(steepest_drop['revenue_delta_pct'])}), active users changed by "
            f"{int(steepest_drop['active_delta']):,}, churn was "
            f"{format_pct(steepest_drop['churn_rate'])}, and the payment failure gap was "
            f"{format_pct(steepest_drop['payment_failure_rate'])}."
        )

    return (
        f"{base} Revenue did not decline month-over-month in this dataset. "
        f"The largest gain was from month {largest_gain['from_month']} to "
        f"{largest_gain['to_month']}: {format_signed_currency(largest_gain['revenue_delta'])} "
        f"({format_signed_pct(largest_gain['revenue_delta_pct'])})."
    )


def build_churn_trend_text(
    metrics: list[dict[str, object]],
    peak_churn: dict[str, object],
    low_churn: dict[str, object],
    avg_churn: float,
) -> str:
    churn_rates = [float(metric["churn_rate"]) for metric in metrics[1:]]
    churn_stdev = statistics.stdev(churn_rates) if len(churn_rates) > 1 else 0.0
    high_churn_threshold = avg_churn + max(churn_stdev * 0.5, 0.01)
    high_churn_months = [
        int(metric["month"])
        for metric in metrics[1:]
        if float(metric["churn_rate"]) >= high_churn_threshold
    ]

    base = (
        f"Average churn from months 2-12 is {avg_churn:.1%}. Churn is lowest in month "
        f"{low_churn['month']} at {format_pct(low_churn['churn_rate'])} and highest in "
        f"month {peak_churn['month']} at {format_pct(peak_churn['churn_rate'])}."
    )

    if high_churn_months:
        month_list = format_month_list(high_churn_months)
        return (
            f"{base} Churn is visibly elevated in {month_list}, which suggests a "
            "specific lifecycle window where retention interventions could have the most impact."
        )

    return (
        f"{base} Churn does not show a sharp isolated spike, so the pattern points more toward "
        "broad lifecycle retention work than a single-month issue."
    )


def build_arpu_trend_text(
    metrics: list[dict[str, object]],
    peak_arpu: dict[str, object],
    low_arpu: dict[str, object],
) -> str:
    first = metrics[0]
    last = metrics[-1]
    arpu_change = pct_change(float(first["arpu"]), float(last["arpu"]))
    peak_failure_metric, avg_failure_rate, is_failure_spike = find_payment_failure_signal(metrics)

    if arpu_change > 0.03:
        interpretation = (
            "This points to a higher-value remaining cohort, lower churn among higher-price plans, "
            "or a better collected revenue mix among retained users."
        )
    elif arpu_change < -0.03:
        interpretation = (
            "This suggests value dilution in the retained base, a weaker plan mix, or more unpaid "
            "active users."
        )
    else:
        interpretation = "This suggests that revenue movement is driven more by user count than by monetization per active user."

    payment_note = (
        f" The largest payment failure gap is month {peak_failure_metric['month']} at "
        f"{format_pct(payment_failure_rate(peak_failure_metric))}, compared with an average "
        f"{format_pct(avg_failure_rate)}."
        if is_failure_spike
        else " Payment failure gaps stay relatively contained across the period."
    )

    return (
        f"ARPU starts at {format_currency(first['arpu'])} and ends at "
        f"{format_currency(last['arpu'])} ({format_signed_pct(arpu_change)}). The lowest ARPU is month "
        f"{low_arpu['month']} at {format_currency(low_arpu['arpu'])}, while the highest ARPU "
        f"is month {peak_arpu['month']} at {format_currency(peak_arpu['arpu'])}. "
        f"{interpretation}{payment_note}"
    )


def build_anomaly_text(
    metrics: list[dict[str, object]],
    failed_checks: list[QualityCheck],
) -> str:
    if failed_checks:
        failed_names = ", ".join(check.name for check in failed_checks)
        return (
            "Critical data quality issues were found and should be fixed before business use. "
            f"Failed checks: {failed_names}."
        )

    peak_failure_metric, avg_failure_rate, is_failure_spike = find_payment_failure_signal(metrics)
    changes = month_over_month_changes(metrics)
    steepest_drop = min(changes, key=lambda item: float(item["revenue_delta"]))

    if is_failure_spike:
        return (
            "No critical data quality issues were found. The main business anomaly is month "
            f"{peak_failure_metric['month']}, where the payment failure gap reaches "
            f"{format_pct(payment_failure_rate(peak_failure_metric))} versus an average "
            f"{format_pct(avg_failure_rate)}."
        )

    if steepest_drop["revenue_delta_pct"] < -0.10:
        return (
            "No critical data quality issues were found. The largest business movement is the "
            f"{steepest_drop['revenue_delta_pct']:.1%} revenue drop from month "
            f"{steepest_drop['from_month']} to {steepest_drop['to_month']}."
        )

    return "No critical data quality issues or major metric anomalies were found."


def build_business_interpretation(
    metrics: list[dict[str, object]],
    checks: list[QualityCheck],
) -> str:
    first = metrics[0]
    last = metrics[-1]
    failed_checks = [check for check in checks if not check.passed]
    revenue_change = pct_change(float(first["monthly_revenue"]), float(last["monthly_revenue"]))
    active_change = pct_change(float(first["active_users"]), float(last["active_users"]))
    arpu_change = pct_change(float(first["arpu"]), float(last["arpu"]))
    churn_rates = [float(metric["churn_rate"]) for metric in metrics[1:]]
    avg_churn = statistics.mean(churn_rates)
    churn_stdev = statistics.stdev(churn_rates) if len(churn_rates) > 1 else 0.0
    peak_churn = max(metrics[1:], key=lambda item: float(item["churn_rate"]))
    high_churn_threshold = avg_churn + max(churn_stdev * 0.5, 0.01)
    high_churn_months = [
        int(metric["month"])
        for metric in metrics[1:]
        if float(metric["churn_rate"]) >= high_churn_threshold
    ]
    peak_failure_metric, avg_failure_rate, is_failure_spike = find_payment_failure_signal(metrics)
    changes = month_over_month_changes(metrics)
    steepest_drop = min(changes, key=lambda item: float(item["revenue_delta"]))

    insights: list[str] = []

    if failed_checks:
        insights.append(
            "Data quality must be fixed before using the report for decisions: "
            + ", ".join(check.name for check in failed_checks)
            + "."
        )

    if revenue_change < -0.05 and active_change < -0.05:
        insights.append(
            f"Retention is the main pressure point: active users changed by {active_change:.1%} "
            f"and revenue changed by {revenue_change:.1%}, so the shrinking subscriber base is "
            "the primary revenue drag."
        )
    elif revenue_change < -0.05 and active_change >= -0.05:
        insights.append(
            f"Revenue fell by {revenue_change:.1%} while active users were broadly stable "
            f"({active_change:.1%}), so monetization, payment collection, or plan mix should be "
            "investigated first."
        )
    elif revenue_change >= 0 and active_change < -0.05:
        insights.append(
            f"Revenue changed by {revenue_change:.1%} despite active users changing by "
            f"{active_change:.1%}; stronger ARPU or plan mix is offsetting churn for now."
        )
    else:
        insights.append(
            f"Revenue and active users are relatively stable over the period "
            f"({revenue_change:.1%} revenue, {active_change:.1%} active users), so there is no "
            "single dominant deterioration signal."
        )

    if high_churn_months:
        month_list = format_month_list(high_churn_months)
        insights.append(
            f"Churn is concentrated around {month_list}; the peak is month "
            f"{peak_churn['month']} at {format_pct(peak_churn['churn_rate'])} versus average "
            f"{avg_churn:.1%}. This is the best lifecycle window to investigate onboarding, "
            "engagement, renewal messaging, or pricing friction."
        )
    else:
        insights.append(
            f"Churn is relatively even across the cohort lifecycle: peak churn is month "
            f"{peak_churn['month']} at {format_pct(peak_churn['churn_rate'])} versus average "
            f"{avg_churn:.1%}. Broad retention improvements are likely more useful than a "
            "single-month intervention."
        )

    if is_failure_spike:
        insights.append(
            f"Payment collection has a visible issue in month {peak_failure_metric['month']}: "
            f"{format_pct(payment_failure_rate(peak_failure_metric))} of active users did not pay, "
            f"compared with an average {format_pct(avg_failure_rate)}. Dunning, card retries, "
            "and billing recovery could recover revenue without changing acquisition."
        )
    elif avg_failure_rate > 0.04:
        insights.append(
            f"Payment failures are not isolated to one month: the average active-user payment gap "
            f"is {format_pct(avg_failure_rate)}. Billing reliability should be treated as a "
            "recurring revenue lever."
        )
    else:
        insights.append(
            f"Payment failures are relatively contained: the average active-user payment gap is "
            f"{format_pct(avg_failure_rate)}, so churn and active base size matter more than "
            "billing leakage in this dataset."
        )

    if arpu_change > 0.03:
        insights.append(
            f"ARPU increased by {arpu_change:.1%}; if this is not caused by payment noise, the "
            "remaining cohort may be skewing toward higher-value plans. Retention work should "
            "prioritize protecting those higher-value users."
        )
    elif arpu_change < -0.03:
        insights.append(
            f"ARPU decreased by {arpu_change:.1%}; the business should inspect plan mix, failed "
            "payments, and whether higher-value users are churning faster."
        )
    else:
        insights.append(
            f"ARPU is broadly stable ({arpu_change:.1%}), so near-term revenue improvement should "
            "focus on churn reduction and payment recovery before upsell."
        )

    if steepest_drop["revenue_delta"] < 0:
        insights.append(
            f"The sharpest revenue movement is month {steepest_drop['from_month']} to "
            f"{steepest_drop['to_month']} ({steepest_drop['revenue_delta_pct']:.1%}). This month "
            "is a useful starting point for root-cause analysis because it combines revenue, "
            "active-user, churn, and payment signals."
        )

    return "\n".join(f"- {insight}" for insight in insights[:5])


def build_report(
    metrics: list[dict[str, object]],
    checks: list[QualityCheck],
) -> str:
    first = metrics[0]
    last = metrics[-1]
    churn_values = [float(metric["churn_rate"]) for metric in metrics[1:]]

    peak_revenue = max(metrics, key=lambda item: float(item["monthly_revenue"]))
    low_revenue = min(metrics, key=lambda item: float(item["monthly_revenue"]))
    peak_churn = max(metrics[1:], key=lambda item: float(item["churn_rate"]))
    low_churn = min(metrics[1:], key=lambda item: float(item["churn_rate"]))
    peak_arpu = max(metrics, key=lambda item: float(item["arpu"]))
    low_arpu = min(metrics, key=lambda item: float(item["arpu"]))

    failed_checks = [check for check in checks if not check.passed]
    revenue_change = pct_change(float(first["monthly_revenue"]), float(last["monthly_revenue"]))
    active_change = pct_change(float(first["active_users"]), float(last["active_users"]))
    arpu_direction = describe_direction(float(first["arpu"]), float(last["arpu"]))
    avg_churn = statistics.mean(churn_values)
    input_csv_label = USER_MONTHS_PATH.relative_to(USER_MONTHS_PATH.parent.parent).as_posix()
    revenue_trend_text = build_revenue_trend_text(metrics, peak_revenue, low_revenue)
    churn_trend_text = build_churn_trend_text(metrics, peak_churn, low_churn, avg_churn)
    arpu_trend_text = build_arpu_trend_text(metrics, peak_arpu, low_arpu)
    business_interpretation = build_business_interpretation(metrics, checks)

    anomaly_text = build_anomaly_text(metrics, failed_checks)

    checks_table = "\n".join(
        f"| {check.name} | {'PASS' if check.passed else 'FAIL'} | {check.details} |"
        for check in checks
    )
    metrics_table = "\n".join(
        "| {month} | {active_users:,} | {paid_users:,} | {churned_users:,} | {revenue} | {churn} | {arpu} |".format(
            month=metric["month"],
            active_users=int(metric["active_users"]),
            paid_users=int(metric["paid_users"]),
            churned_users=int(metric["churned_users"]),
            revenue=format_currency(metric["monthly_revenue"]),
            churn=format_pct(metric["churn_rate"]),
            arpu=format_currency(metric["arpu"]),
        )
        for metric in metrics
    )

    return f"""# Churn & Revenue Report

Generated by `reporting_agent.py` from input CSV `{input_csv_label}`. Run `generate_data.py` to create a new synthetic scenario, or pass `--seed` to reproduce a specific scenario.

## 1. Executive summary

The synthetic cohort starts with {int(first["active_users"]):,} active subscribers in month 1 and ends with {int(last["active_users"]):,} active subscribers in month 12 ({active_change:.1%}). Monthly revenue {describe_direction(float(first["monthly_revenue"]), float(last["monthly_revenue"]))} from {format_currency(first["monthly_revenue"])} to {format_currency(last["monthly_revenue"])} ({revenue_change:.1%}). The largest business pressure is churn: as the cohort shrinks, revenue declines even though ARPU {arpu_direction}.

## 2. Monthly revenue trend

{revenue_trend_text}

## 3. Churn trend

{churn_trend_text}

## 4. ARPU trend

{arpu_trend_text}

## 5. Data quality checks

{anomaly_text}

| Check | Status | Details |
| --- | --- | --- |
{checks_table}

## 6. Business interpretation

{business_interpretation}

## Monthly metrics

| Month | Active users | Paid users | Churned users | Monthly revenue | Churn rate | ARPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
{metrics_table}

## Agent notes

The reporting agent separates work into data intake, metric calculation, validation, and narrative synthesis. Synthetic data generation is intentionally isolated in `generate_data.py`, so the agent behaves like it received a dataset from an external folder.

- System prompt: {REPORT_PROMPTS["system"]}
- Data intake prompt: {REPORT_PROMPTS["data_intake"]}
- Trend prompt: {REPORT_PROMPTS["trend_analysis"]}
- Business interpretation prompt: {REPORT_PROMPTS["business_interpretation"]}
- Guardrails prompt: {REPORT_PROMPTS["guardrails"]}
"""


def read_user_month_csv(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        raise FileNotFoundError(
            f"Input CSV not found: {path}. Run generate_data.py first or place a CSV at this path."
        )

    with path.open("r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        missing_fields = [
            field for field in USER_MONTH_FIELDNAMES if field not in (reader.fieldnames or [])
        ]
        if missing_fields:
            raise ValueError(f"Input CSV is missing fields: {missing_fields}")
        return list(reader)


def write_csv(path: Path, rows: Iterable[dict[str, object]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_report(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main() -> None:
    try:
        rows = read_user_month_csv(USER_MONTHS_PATH)
    except (FileNotFoundError, ValueError) as error:
        print(f"Input error: {error}")
        raise SystemExit(1) from error

    metrics = calculate_monthly_metrics(rows)
    checks = run_quality_checks(rows, metrics)
    report = build_report(metrics, checks)

    write_csv(MONTHLY_METRICS_PATH, metrics, METRICS_FIELDNAMES)
    write_report(REPORT_PATH, report)

    failed_checks = [check for check in checks if not check.passed]
    print(f"Read {USER_MONTHS_PATH}")
    print(f"Wrote {MONTHLY_METRICS_PATH}")
    print(f"Wrote {REPORT_PATH}")
    print(f"Quality checks: {len(checks) - len(failed_checks)}/{len(checks)} passed")
    if failed_checks:
        for check in failed_checks:
            print(f"FAILED: {check.name} - {check.details}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
