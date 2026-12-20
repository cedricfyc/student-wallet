"""Deterministic planning, forecasting, optimization, and scenario services."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from StudentWallet.expansions.bank_simulation import SimulatedBank, _month_bounds


def _today(timezone: str) -> date:
    return datetime.now(ZoneInfo(timezone)).date()


def _remaining_recurring_in_month(
    recurring_items: list[dict[str, Any]],
    ref_date: date,
    month_end: date,
    day_key: str = "billing_day",
) -> float:
    total = 0.0
    for item in recurring_items:
        if not item.get("active", True):
            continue
        freq = item["frequency"]
        if freq == "monthly":
            due_day = min(int(item[day_key]), month_end.day)
            due_date = date(month_end.year, month_end.month, due_day)
            if ref_date < due_date <= month_end:
                total += float(item["amount"])
        elif freq == "weekly":
            weeks_left = max(0, (month_end - ref_date).days // 7)
            total += float(item["amount"]) * weeks_left
    return round(total, 2)


def _remaining_expected_income_in_month(
    expected_items: list[dict[str, Any]], ref_date: date, month_end: date
) -> float:
    total = 0.0
    for item in expected_items:
        freq = item["frequency"]
        if freq == "monthly":
            due_day = min(int(item["expected_day"]), month_end.day)
            due_date = date(month_end.year, month_end.month, due_day)
            if ref_date < due_date <= month_end:
                total += float(item["amount"])
        elif freq == "once" and item.get("expected_on"):
            due_date = date.fromisoformat(item["expected_on"])
            if ref_date < due_date <= month_end:
                total += float(item["amount"])
    return round(total, 2)


def _recurring_already_paid(
    entries: list[dict[str, Any]], recurring_items: list[dict[str, Any]]
) -> dict[str, float]:
    """Total per category of recorded expenses that are recurring bills.

    Transactions are not linked to recurring items, so a bill is recognised by
    equal category and amount. Each non-weekly item matches at most one expense.
    Without this, one rent payment would be projected as daily spending.
    """
    paid: dict[str, float] = defaultdict(float)
    unused = [(e["category"], round(float(e["amount"]), 2)) for e in entries]
    for item in recurring_items:
        key = (item["category"], round(float(item["amount"]), 2))
        matches = unused.count(key)
        if item["frequency"] != "weekly":
            matches = min(matches, 1)
        for _ in range(matches):
            unused.remove(key)
            paid[key[0]] += key[1]
    return {cat: round(total, 2) for cat, total in paid.items()}


class FinanceService:
    """Owns daily discretionary spending limit and emergency buffer calculations."""

    def __init__(self, bank: SimulatedBank) -> None:
        self._bank = bank

    def calculate_daily_spending_limit(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        as_of: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        ref_date = date.fromisoformat(as_of) if as_of else _today(timezone)
        period = ref_date.strftime("%Y-%m")
        month_start, month_end = _month_bounds(period)
        days_remaining = max(1, (month_end - ref_date).days + 1)

        bal = self._bank.get_account_balance(
            student_id, account_id, as_of=as_of, timezone=timezone
        )
        rec = self._bank.get_recurring_expenses(student_id, account_id, status="active")
        rec_inc = self._bank.get_recurring_income(student_id, account_id)
        inc = self._bank.get_income(
            student_id, account_id, date_from=month_start.isoformat(), date_to=ref_date.isoformat(), timezone=timezone
        )

        upcoming_bills = _remaining_recurring_in_month(
            rec["recurring_expenses"], ref_date, month_end
        )
        upcoming_income = round(
            _remaining_expected_income_in_month(
                inc["expected_deposits"], ref_date, month_end
            )
            + _remaining_recurring_in_month(
                rec_inc["recurring_income"], ref_date, month_end, "pay_day"
            ),
            2,
        )
        discretionary_pool = round(
            bal["available_balance"] + upcoming_income - upcoming_bills, 2
        )
        safe_daily_limit = round(max(0.0, discretionary_pool) / days_remaining, 2)

        return {
            "currency": bal["currency"],
            "period": {"from": ref_date.isoformat(), "to": month_end.isoformat()},
            "days_remaining": days_remaining,
            "available_balance": bal["available_balance"],
            "upcoming_recurring_bills": upcoming_bills,
            "upcoming_expected_income": upcoming_income,
            "discretionary_pool": discretionary_pool,
            "safe_daily_spending_limit": safe_daily_limit,
        }

    def calculate_emergency_buffer(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        essential_categories: list[str],
        lookback_days: int = 90,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        today = _today(timezone)
        window = max(7, lookback_days)
        start = today - timedelta(days=window)

        bal = self._bank.get_account_balance(student_id, account_id, timezone=timezone)
        cat_data = self._bank.get_spending_by_category(
            student_id, account_id, date_from=start.isoformat(), date_to=today.isoformat()
        )
        essential_set = set(essential_categories)
        essential_total = round(
            sum(c["total"] for c in cat_data["categories"] if c["category"] in essential_set),
            2,
        )
        daily_burn = round(essential_total / window, 2)
        days_covered = (
            round(max(0.0, bal["available_balance"]) / daily_burn, 1)
            if daily_burn > 0
            else None
        )

        return {
            "currency": bal["currency"],
            "period": {"from": start.isoformat(), "to": today.isoformat()},
            "essential_categories": sorted(essential_set),
            "available_balance": bal["available_balance"],
            "essential_spending_in_window": essential_total,
            "avg_daily_essential_spend": daily_burn,
            "estimated_days_covered": days_covered,
        }


class ForecastService:
    """Owns month-end cash projection and overspending breach detection."""

    def __init__(self, bank: SimulatedBank) -> None:
        self._bank = bank

    def forecast_end_of_month_balance(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        period: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        today = _today(timezone)
        current_period = today.strftime("%Y-%m")
        target_period = period or current_period
        if target_period != current_period:
            raise ValueError(
                f"Balance forecasts are only available for the current month ({current_period})."
            )
        month_start, month_end = _month_bounds(target_period)
        ref_date = today
        days_elapsed = max(1, (ref_date - month_start).days + 1)
        days_remaining = max(0, (month_end - ref_date).days)

        bal = self._bank.get_account_balance(student_id, account_id, timezone=timezone)
        spent = self._bank.get_expenses(
            student_id, account_id, date_from=month_start.isoformat(), date_to=ref_date.isoformat(), limit=500
        )
        spent_mtd = spent["total_expenses"]
        rec = self._bank.get_recurring_expenses(student_id, account_id, status="active")
        rec_inc = self._bank.get_recurring_income(student_id, account_id)
        inc = self._bank.get_income(
            student_id, account_id, date_from=month_start.isoformat(), date_to=ref_date.isoformat(), timezone=timezone
        )

        # Separate non-recurring daily pace from known upcoming bills.
        bills_paid = sum(
            _recurring_already_paid(spent["entries"], rec["recurring_expenses"]).values()
        )
        daily_variable_pace = round((spent_mtd - bills_paid) / days_elapsed, 2)
        projected_variable_remaining = round(daily_variable_pace * days_remaining, 2)
        upcoming_bills = _remaining_recurring_in_month(rec["recurring_expenses"], ref_date, month_end)
        upcoming_income = round(
            _remaining_expected_income_in_month(inc["expected_deposits"], ref_date, month_end)
            + _remaining_recurring_in_month(
                rec_inc["recurring_income"], ref_date, month_end, "pay_day"
            ),
            2,
        )

        projected_eom = round(
            bal["available_balance"] + upcoming_income - upcoming_bills - projected_variable_remaining,
            2,
        )
        return {
            "currency": bal["currency"],
            "period": {"month": target_period, "from": month_start.isoformat(), "to": month_end.isoformat()},
            "days_elapsed": days_elapsed,
            "days_remaining": days_remaining,
            "current_available_balance": bal["available_balance"],
            "spent_month_to_date": spent_mtd,
            "daily_spending_pace": daily_variable_pace,
            "projected_remaining_spending": projected_variable_remaining,
            "upcoming_recurring_bills": upcoming_bills,
            "upcoming_expected_income": upcoming_income,
            "projected_end_of_month_balance": projected_eom,
            "risk_of_deficit": projected_eom < 0,
        }

    def predict_overspending(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        period: Optional[str] = None,
        category: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        today = _today(timezone)
        target_period = period or today.strftime("%Y-%m")
        month_start, month_end = _month_bounds(target_period)
        days_in_month = calendar.monthrange(month_start.year, month_start.month)[1]
        days_elapsed = max(1, min(days_in_month, (today - month_start).days + 1))

        status = self._bank.get_budget_status(
            student_id, account_id, period=target_period, timezone=timezone
        )
        recurring = self._bank.get_recurring_expenses(
            student_id, account_id, status="active"
        )["recurring_expenses"]
        entries = self._bank.get_expenses(
            student_id,
            account_id,
            date_from=month_start.isoformat(),
            date_to=month_end.isoformat(),
            limit=500,
        )["entries"]
        bills_paid = _recurring_already_paid(entries, recurring)
        ref_date = min(today, month_end)

        alerts = []
        for row in status["categories"]:
            if category and row["category"] != category:
                continue
            budgeted = row["budgeted"]
            actual = row["actual"]
            if budgeted <= 0:
                continue
            paid = bills_paid.get(row["category"], 0.0)
            upcoming = _remaining_recurring_in_month(
                [r for r in recurring if r["category"] == row["category"]], ref_date, month_end
            )
            # Bills count once; only the remaining spending is extrapolated.
            projected = round(
                paid + upcoming + ((actual - paid) / days_elapsed) * days_in_month, 2
            )
            overrun = round(projected - budgeted, 2)
            if overrun > 0:
                alerts.append(
                    {
                        "category": row["category"],
                        "budgeted": budgeted,
                        "actual_so_far": actual,
                        "projected_month_end": projected,
                        "projected_overrun": overrun,
                        "already_breached": actual > budgeted,
                    }
                )

        return {
            "currency": status["currency"],
            "period": status["period"],
            "days_elapsed": days_elapsed,
            "days_in_month": days_in_month,
            "overspending_likely": len(alerts) > 0,
            "at_risk_categories": alerts,
        }


class BudgetOptimizerService:
    """Rule-based category budget reallocation recommendations."""

    DISCRETIONARY_ORDER = ("entertainment", "clothing", "subscriptions", "food", "other")

    def __init__(self, bank: SimulatedBank) -> None:
        self._bank = bank
        self._forecast = ForecastService(bank)

    def recommend_budget_adjustments(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        period: Optional[str] = None,
        target_savings: Optional[float] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        target_period = period or _today(timezone).strftime("%Y-%m")
        status = self._bank.get_budget_status(student_id, account_id, period=target_period, timezone=timezone)
        risk = self._forecast.predict_overspending(student_id, account_id, period=target_period, timezone=timezone)

        total_overrun = sum(a["projected_overrun"] for a in risk["at_risk_categories"])
        needed_cut = round(max(0.0, total_overrun + (target_savings or 0.0)), 2)

        cat_map = {c["category"]: c for c in status["categories"]}
        recommendations = []
        remaining_to_cut = needed_cut

        for cat in self.DISCRETIONARY_ORDER:
            if remaining_to_cut <= 0:
                break
            entry = cat_map.get(cat)
            if not entry:
                continue
            base = entry["budgeted"] if entry["budgeted"] > 0 else entry["actual"]
            max_trim = round(base * 0.25, 2)  # cap suggested cut at 25% per category
            if max_trim <= 0:
                continue
            suggested_cut = round(min(remaining_to_cut, max_trim), 2)
            recommendations.append(
                {
                    "category": cat,
                    "current_budget": entry["budgeted"],
                    "actual_so_far": entry["actual"],
                    "suggested_reduction": suggested_cut,
                    "proposed_budget": round(max(0.0, base - suggested_cut), 2),
                    "reason": "Discretionary category trim to cover projected overrun/savings target.",
                }
            )
            remaining_to_cut = round(remaining_to_cut - suggested_cut, 2)

        return {
            "currency": status["currency"],
            "period": status["period"],
            "target_reduction": needed_cut,
            "achievable_reduction": round(needed_cut - remaining_to_cut, 2),
            "unmet_gap": remaining_to_cut,
            "recommendations": recommendations,
        }


class ScenarioService:
    """What-if comparison against current monthly forecast baseline."""

    def __init__(self, bank: SimulatedBank) -> None:
        self._bank = bank
        self._forecast = ForecastService(bank)

    def simulate_budget_scenario(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        category_deltas: dict[str, float],
        income_delta: float = 0.0,
        period: Optional[str] = None,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        baseline = self._forecast.forecast_end_of_month_balance(
            student_id, account_id, period=period, timezone=timezone
        )
        total_expense_delta = round(sum(category_deltas.values()), 2)
        net_impact = round(float(income_delta) - total_expense_delta, 2)
        scenario_eom = round(baseline["projected_end_of_month_balance"] + net_impact, 2)

        return {
            "currency": baseline["currency"],
            "period": baseline["period"],
            "baseline_eom_balance": baseline["projected_end_of_month_balance"],
            "scenario_eom_balance": scenario_eom,
            "net_monthly_impact": net_impact,
            "income_delta": round(float(income_delta), 2),
            "total_expense_delta": total_expense_delta,
            "category_deltas": category_deltas,
            "avoids_deficit": baseline["risk_of_deficit"] and scenario_eom >= 0,
        }


class SubscriptionRulesService:
    """Identifies duplicate or potentially cancellable recurring subscriptions."""

    def __init__(self, bank: SimulatedBank) -> None:
        self._bank = bank

    def find_subscription_savings(
        self,
        student_id: str,
        account_id: Optional[int],
        *,
        lookback_days: int = 90,
        timezone: str = "Europe/Berlin",
    ) -> dict[str, Any]:
        today = _today(timezone)
        start = today - timedelta(days=max(30, lookback_days))

        rec = self._bank.get_recurring_expenses(student_id, account_id, status="active")
        items = rec["recurring_expenses"]

        by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in items:
            by_category[item["category"]].append(item)

        candidates = []
        seen_ids: set[int] = set()

        # Rule 1: duplicate or overlapping recurring charges in subscriptions/entertainment
        for cat in ("subscriptions", "entertainment"):
            group = by_category.get(cat, [])
            if len(group) > 1:
                for item in group:
                    if item["id"] not in seen_ids:
                        seen_ids.add(item["id"])
                        candidates.append(
                            {
                                **item,
                                "flag": "multiple_in_category",
                                "potential_monthly_saving": round(
                                    SimulatedBank._monthly_equivalent(
                                        item["amount"], item["frequency"]
                                    ),
                                    2,
                                ),
                            }
                        )

        # Rule 2: flag standalone subscriptions category items for review
        for item in by_category.get("subscriptions", []):
            if item["id"] not in seen_ids:
                seen_ids.add(item["id"])
                candidates.append(
                    {
                        **item,
                        "flag": "discretionary_subscription",
                        "potential_monthly_saving": round(
                            SimulatedBank._monthly_equivalent(item["amount"], item["frequency"]), 2
                        ),
                    }
                )

        for item in candidates:
            yearly = item["amount"] * {"weekly": 52, "monthly": 12, "yearly": 1}[item["frequency"]]
            item["potential_annual_saving"] = round(yearly, 2)

        potential_monthly = round(sum(c["potential_monthly_saving"] for c in candidates), 2)
        return {
            "currency": rec["currency"],
            "period": {"from": start.isoformat(), "to": today.isoformat()},
            "requires_user_confirmation": True,
            "potential_monthly_savings": potential_monthly,
            "potential_annual_savings": round(potential_monthly * 12.0, 2),
            "candidates": candidates,
        }