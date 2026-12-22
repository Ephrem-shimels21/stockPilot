"""Demand forecast: plain maths, no AI, so every number can be explained.

  1. Learn how much hot days and holidays change sales of each dish.
  2. Average recent sales on the same weekday, with those effects removed.
  3. Multiply by the effects that apply to the day we are predicting.
  4. Convert dishes into ingredients through the recipes.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

HOT_FROM_C = 28.0
WEEKS_TO_AVERAGE = 6
# Pretend we have already seen this many days with "no effect". It stops one
# unusual day from producing an extreme multiplier.
CAUTION_DAYS = 2


@dataclass(frozen=True)
class DayType:
    max_temp_c: float
    is_holiday: bool = False

    @property
    def is_hot(self) -> bool:
        return self.max_temp_c >= HOT_FROM_C


@dataclass(frozen=True)
class DishForecast:
    quantity: float
    baseline: float
    hot_factor: float  # 1.0 when the day is not hot
    holiday_factor: float  # 1.0 when the day is not a holiday
    reason: str


Sales = Mapping[date, int]
Days = Mapping[date, DayType]


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _learn_factor(sales: Sales, normal: Mapping[int, float], days: list[date]) -> float:
    """Actual sales on special days / sales expected on normal days."""
    usable = [d for d in days if normal.get(d.weekday(), 0) > 0]
    if not usable:
        return 1.0
    expected = [normal[d.weekday()] for d in usable]
    caution = CAUTION_DAYS * _mean(expected)
    return (sum(sales[d] for d in usable) + caution) / (sum(expected) + caution)


def forecast_dish(sales: Sales, days: Days, target: date, target_type: DayType) -> DishForecast:
    # Only the past may be used. This is also what keeps the backtest honest.
    past = sorted(d for d in sales if d < target and d in days)

    normal_days = [d for d in past if not days[d].is_hot and not days[d].is_holiday]
    normal = {
        weekday: _mean([sales[d] for d in normal_days if d.weekday() == weekday])
        for weekday in range(7)
    }
    hot = _learn_factor(sales, normal, [d for d in past if days[d].is_hot and not days[d].is_holiday])
    holiday = _learn_factor(sales, normal, [d for d in past if days[d].is_holiday and not days[d].is_hot])

    def effect(day: DayType) -> tuple[float, float]:
        return (hot if day.is_hot else 1.0, holiday if day.is_holiday else 1.0)

    same_weekday = [d for d in past if d.weekday() == target.weekday()][-WEEKS_TO_AVERAGE:]
    cleaned = []
    for d in same_weekday:
        hot_then, holiday_then = effect(days[d])
        combined = hot_then * holiday_then
        if combined > 0:
            cleaned.append(sales[d] / combined)
    baseline = _mean(cleaned)

    hot_now, holiday_now = effect(target_type)
    reason = f"Usual {target:%A}: {baseline:.0f}"
    if target_type.is_hot:
        reason += f", hot day {hot_now - 1:+.0%}"
    if target_type.is_holiday:
        reason += f", holiday {holiday_now - 1:+.0%}"
    return DishForecast(baseline * hot_now * holiday_now, baseline, hot_now, holiday_now, reason)


def to_ingredients(
    dish_quantities: Mapping[int, float], recipes: Mapping[int, Mapping[int, float]]
) -> dict[int, float]:
    """20 burgers x 0.15 kg beef = 3 kg beef, summed over every dish."""
    needed: dict[int, float] = {}
    for dish_id, quantity in dish_quantities.items():
        for ingredient_id, per_portion in recipes.get(dish_id, {}).items():
            needed[ingredient_id] = needed.get(ingredient_id, 0.0) + quantity * per_portion
    return needed


def backtest(sales_by_dish: Mapping[int, Sales], days: Days, test_days: int = 28) -> dict:
    """Replay past days, predicting each from earlier data only.

    Error = total units wrong / total units sold (lower is better), compared with
    the simple guess "same as this weekday last week".
    """
    wrong = simple_wrong = sold = 0.0
    tested = sorted(days)[-test_days:]
    for day in tested:
        for sales in sales_by_dish.values():
            last_week = day - timedelta(days=7)
            if day not in sales or last_week not in sales:
                continue
            actual = sales[day]
            wrong += abs(forecast_dish(sales, days, day, days[day]).quantity - actual)
            simple_wrong += abs(sales[last_week] - actual)
            sold += actual
    if sold == 0:
        raise ValueError("Not enough sales history to test the forecast")
    return {
        "days_tested": len(tested),
        "forecast_error": round(wrong / sold, 3),
        "simple_guess_error": round(simple_wrong / sold, 3),
    }
