from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from settings import (
    GENERATION_METADATA_PATH,
    MONTHS,
    PLANS,
    USER_COUNT,
    USER_MONTH_FIELDNAMES,
    USER_MONTHS_PATH,
)


PLAN_CHURN_MULTIPLIER = {
    "basic": 1.12,
    "plus": 0.94,
    "premium": 0.72,
}


@dataclass(frozen=True)
class User:
    user_id: str
    plan: str
    monthly_price: float


@dataclass(frozen=True)
class Scenario:
    seed: int
    plan_mix: list[tuple[str, float]]
    churn_rates: dict[int, float]
    payment_failure_rates: dict[int, float]
    churn_shock_month: int
    payment_failure_shock_month: int


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(value, maximum))


def create_seed(seed: int | None) -> int:
    if seed is not None:
        return seed
    return random.SystemRandom().randrange(1, 2**31)


def build_plan_mix(rng: random.Random) -> list[tuple[str, float]]:
    basic_weight = rng.uniform(0.45, 0.63)
    premium_weight = rng.uniform(0.10, 0.22)
    plus_weight = 1.0 - basic_weight - premium_weight
    return [
        ("basic", basic_weight),
        ("plus", plus_weight),
        ("premium", premium_weight),
    ]


def build_churn_rates(rng: random.Random) -> tuple[dict[int, float], int]:
    base_rate = rng.uniform(0.035, 0.060)
    trend = rng.uniform(-0.004, 0.006)
    churn_shock_month = rng.randint(4, 10)
    shock_lift = rng.uniform(0.030, 0.075)
    shock_width = rng.choice([1, 2])

    rates = {1: 0.0}
    for month in MONTHS[1:]:
        lifecycle_rate = base_rate + trend * (month - 2)
        shock_distance = abs(month - churn_shock_month)
        shock = max(0.0, shock_lift * (1 - shock_distance / (shock_width + 1)))
        noise = rng.uniform(-0.008, 0.008)
        rates[month] = round(clamp(lifecycle_rate + shock + noise, 0.018, 0.150), 4)

    return rates, churn_shock_month


def build_payment_failure_rates(rng: random.Random) -> tuple[dict[int, float], int]:
    base_rate = rng.uniform(0.014, 0.030)
    payment_failure_shock_month = rng.randint(3, 11)
    shock_lift = rng.uniform(0.030, 0.080)

    rates = {}
    for month in MONTHS:
        shock_distance = abs(month - payment_failure_shock_month)
        shock = shock_lift if shock_distance == 0 else shock_lift * 0.35 if shock_distance == 1 else 0.0
        noise = rng.uniform(-0.006, 0.006)
        rates[month] = round(clamp(base_rate + shock + noise, 0.006, 0.130), 4)

    return rates, payment_failure_shock_month


def build_scenario(seed: int | None = None) -> Scenario:
    scenario_seed = create_seed(seed)
    rng = random.Random(scenario_seed)
    plan_mix = build_plan_mix(rng)
    churn_rates, churn_shock_month = build_churn_rates(rng)
    payment_failure_rates, payment_failure_shock_month = build_payment_failure_rates(rng)
    return Scenario(
        seed=scenario_seed,
        plan_mix=plan_mix,
        churn_rates=churn_rates,
        payment_failure_rates=payment_failure_rates,
        churn_shock_month=churn_shock_month,
        payment_failure_shock_month=payment_failure_shock_month,
    )


def weighted_choice(rng: random.Random, options: list[tuple[str, float]]) -> str:
    threshold = rng.random()
    cumulative = 0.0
    for value, weight in options:
        cumulative += weight
        if threshold <= cumulative:
            return value
    return options[-1][0]


def create_users(rng: random.Random, plan_mix: list[tuple[str, float]]) -> list[User]:
    users = []
    for index in range(1, USER_COUNT + 1):
        plan = weighted_choice(rng, plan_mix)
        users.append(
            User(
                user_id=f"U{index:04d}",
                plan=plan,
                monthly_price=PLANS[plan],
            )
        )
    return users


def churn_probability(user: User, month: int, churn_rates: dict[int, float]) -> float:
    return churn_rates[month] * PLAN_CHURN_MULTIPLIER[user.plan]


def generate_synthetic_data(scenario: Scenario) -> list[dict[str, object]]:
    rng = random.Random(scenario.seed)
    users = create_users(rng, scenario.plan_mix)
    active_user_ids = {user.user_id for user in users}
    rows: list[dict[str, object]] = []

    for month in MONTHS:
        if month > 1:
            churned_this_month = set()
            for user in users:
                if user.user_id not in active_user_ids:
                    continue
                if rng.random() < churn_probability(user, month, scenario.churn_rates):
                    churned_this_month.add(user.user_id)
            active_user_ids -= churned_this_month

        for user in users:
            is_active = user.user_id in active_user_ids
            if is_active and rng.random() >= scenario.payment_failure_rates[month]:
                payment_status = "paid"
                amount_paid = user.monthly_price
            else:
                payment_status = "failed"
                amount_paid = 0.0

            rows.append(
                {
                    "user_id": user.user_id,
                    "month": month,
                    "plan": user.plan,
                    "monthly_price": f"{user.monthly_price:.2f}",
                    "payment_status": payment_status,
                    "amount_paid": f"{amount_paid:.2f}",
                    "is_active": str(is_active).lower(),
                }
            )

    return rows


def write_metadata(path: Path, scenario: Scenario) -> None:
    metadata = {
        "seed": scenario.seed,
        "user_count": USER_COUNT,
        "months": MONTHS,
        "plan_mix": {plan: round(weight, 4) for plan, weight in scenario.plan_mix},
        "churn_rates": {str(month): rate for month, rate in scenario.churn_rates.items()},
        "payment_failure_rates": {
            str(month): rate for month, rate in scenario.payment_failure_rates.items()
        },
        "churn_shock_month": scenario.churn_shock_month,
        "payment_failure_shock_month": scenario.payment_failure_shock_month,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def write_csv(path: Path, rows: Iterable[dict[str, object]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate synthetic subscription cohort data for the reporting agent."
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Optional seed for reproducing a specific scenario. Without it, a new scenario is generated.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    scenario = build_scenario(args.seed)
    rows = generate_synthetic_data(scenario)
    write_csv(USER_MONTHS_PATH, rows, USER_MONTH_FIELDNAMES)
    write_metadata(GENERATION_METADATA_PATH, scenario)

    print(f"Wrote {USER_MONTHS_PATH}")
    print(f"Wrote {GENERATION_METADATA_PATH}")
    print(f"Rows: {len(rows)}")
    print(f"Scenario seed: {scenario.seed}")
    print(f"Churn shock month: {scenario.churn_shock_month}")
    print(f"Payment failure shock month: {scenario.payment_failure_shock_month}")


if __name__ == "__main__":
    main()
