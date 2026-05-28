# Reporting AI Agent Test Case

Small AI/reporting-agent project for churn and revenue analysis in a subscription fintech cohort.

## What It Does

The solution:

1. Generates synthetic monthly data for 1,000 users over 12 months.
2. Calculates monthly active users, paid users, churned users, revenue, churn rate, and ARPU.
3. Runs data quality and consistency checks.
4. Writes a concise business report with trends, anomalies, and recommendations.

## How To Run

No external Python packages are required.

Run the files in this order:

1. `generate_data.py` - creates the input CSV.
2. `reporting_agent.py` - reads the CSV, calculates metrics, validates data, and writes the report.

First generate the input dataset:

```bash
python generate_data.py
```

Then run the reporting agent against the CSV from the `data` folder:

```bash
python reporting_agent.py
```

On Windows, these may also work:

```bash
py generate_data.py
py reporting_agent.py
```

By default, `generate_data.py` creates a new synthetic scenario on each run. To reproduce a specific scenario, pass an explicit seed:

```bash
python generate_data.py --seed 42
python reporting_agent.py
```

## Output Files

After running the script, the project contains:

- `data/synthetic_user_months.csv` - generated user-month level dataset.
- `data/generation_metadata.json` - seed and generated scenario parameters.
- `data/monthly_metrics.csv` - aggregated monthly metrics.
- `reports/final_report.md` - final churn and revenue report.

## Submission Checklist

This repository includes everything requested in the test task:

1. `README.md` - setup, run order, assumptions, metric definitions, and agentic approach.
2. Solution code:
   - `generate_data.py`
   - `reporting_agent.py`
   - `settings.py`
3. Synthetic data:
   - `data/synthetic_user_months.csv`
   - `data/generation_metadata.json`
4. Final report:
   - `reports/final_report.md`
5. Agentic approach description:
   - agent role;
   - agent structure;
   - where deterministic code calculations are used;
   - prompts used;
   - checks, constraints, and guardrails;
   - why this approach was chosen.

## Scripts

- `generate_data.py` - creates the input CSV in `data/synthetic_user_months.csv`; every default run creates a new scenario.
- `reporting_agent.py` - reads `data/synthetic_user_months.csv`, validates it, calculates metrics, and writes the report.
- `settings.py` - shared paths, field names, months, plans, and reproducibility constants.

`settings.py` is not a script to run directly. It is a shared configuration module imported by `generate_data.py` and `reporting_agent.py`.

## File Responsibilities

`settings.py` contains shared constants only:

- where files should be read from and written to;
- expected field names;
- month range;
- user count;
- plan prices;
- optional random seed and generated scenario metadata.

`reporting_agent.py` contains the reporting logic:

- reads the already generated CSV from `data/synthetic_user_months.csv`;
- calculates monthly metrics;
- runs guardrail checks;
- builds the markdown report;
- writes `data/monthly_metrics.csv` and `reports/final_report.md`.

The intended execution flow is:

```text
settings.py
   is imported by
generate_data.py -> data/synthetic_user_months.csv + data/generation_metadata.json
   then
reporting_agent.py -> data/monthly_metrics.csv + reports/final_report.md
```

## Dataset Fields

`data/synthetic_user_months.csv` includes:

- `user_id`
- `month`
- `plan`
- `monthly_price`
- `payment_status`
- `amount_paid`
- `is_active`

Plans are `basic`, `plus`, and `premium`. Monthly prices are fixed per plan.

## Metric Definitions

- `active_users`: users with `is_active=true` in the month.
- `paid_users`: users with `payment_status=paid` in the month.
- `churned_users`: users who were active in the previous month and inactive in the current month.
- `monthly_revenue`: sum of `amount_paid` in the month.
- `churn_rate`: `churned_users / previous_month_active_users`. Month 1 churn rate is `0`.
- `arpu`: `monthly_revenue / active_users`.

## Assumptions

- All 1,000 users are acquired in month 1.
- There is no new acquisition after month 1.
- Every user has one row per month.
- Once a user churns, they remain inactive for the rest of the 12-month period.
- Active users can have a failed payment in a month. In that case, `amount_paid=0`, but they are still counted as active.
- Inactive users always have `payment_status=failed` and `amount_paid=0`.
- Each default generation run creates a different scenario with variable plan mix, churn curve, churn shock month, and payment failure shock month.
- Scenario parameters are written to `data/generation_metadata.json`.

## Agentic Approach

The reporting agent acts as a careful analytics assistant. Its job is to orchestrate the workflow, choose the right deterministic tools, validate outputs, and turn the results into a readable business narrative.

The project separates data generation from reporting. `generate_data.py` simulates the dataset, while `reporting_agent.py` behaves as an agent that receives a CSV from the `data` folder.

The reporting agent is implemented as a staged pipeline in `reporting_agent.py`:

1. Read the input CSV from `data/synthetic_user_months.csv`.
2. Calculate metrics from the raw dataset.
3. Run guardrail checks against the raw data and calculated metrics.
4. Build a markdown report from verified numbers.
5. Fail the run if any critical data quality check fails.

Regular Python code is used for all numeric work: synthetic generation, aggregations, churn calculations, ARPU, and validations. The narrative layer uses prompt-like instructions stored in `REPORT_PROMPTS` to document how an LLM-style reporting agent should behave. The generator is variable by default, while `--seed` allows a specific scenario to be reproduced.

Prompts used:

- System: "You are a careful reporting agent for a subscription fintech company. Use deterministic calculations as source of truth. Do not invent metrics."
- Data intake: "Read the user-month CSV from the data folder as the only input dataset. If the file is missing or malformed, stop before writing business conclusions."
- Trend analysis: "Given monthly revenue, churn, active users and ARPU, identify trend direction, peaks, troughs, anomalies and business implications in concise language."
- Business interpretation: "Generate business interpretation only from calculated metrics: revenue movement, active user loss, churn peaks, payment failure gaps, ARPU change and failed checks."
- Guardrails: "Before writing the report, verify row counts, valid statuses, revenue formulas, churn definitions, monotonic active users and duplicate user-month rows."

## Guardrails And Checks

The script validates:

- Expected row count: `1,000 users * 12 months = 12,000 rows`.
- Exactly 1,000 unique users.
- Months 1-12 are present.
- No duplicate user-month rows.
- Only valid payment statuses.
- Only valid plan names.
- `amount_paid` matches payment status.
- Inactive users do not pay.
- Active users are non-increasing over time.
- No reactivation after churn.
- Monthly revenue matches the raw data aggregation.

## Why This Approach

For this task, deterministic calculations are safer than asking an LLM to compute metrics directly. Separating generation from reporting also makes the agent closer to a real analytics workflow: it consumes an input dataset, validates it, calculates source-of-truth metrics, applies guardrails, and only then writes the business interpretation. This keeps the numbers auditable while still producing a concise executive-style report.
