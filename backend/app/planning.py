"""Loads sales history and runs the forecast for a day.

Used by the forecast page, the order planner and the recovery agent, so all
three always work from the same numbers.
"""
from datetime import date

from sqlmodel import Session, select

from .forecast import DayType, DishForecast, forecast_dish, to_ingredients
from .models import DailySales, DayInfo, RecipeLine
from .weather import fetch_max_temp


class NoHistoryError(Exception):
    """There are no sales yet, so nothing can be forecast."""


def load_history(session: Session) -> tuple[dict[int, dict[date, int]], dict[date, DayType]]:
    sales: dict[int, dict[date, int]] = {}
    for row in session.exec(select(DailySales)):
        sales.setdefault(row.dish_id, {})[row.day] = row.quantity
    days = {d.day: DayType(d.max_temp_c, d.is_holiday) for d in session.exec(select(DayInfo))}
    if not sales or not days:
        raise NoHistoryError("No sales history yet. Run: python -m app.seed")
    return sales, days


def predict(
    session: Session, target: date, temp: float | None = None, holiday: bool = False
) -> tuple[dict[int, DishForecast], dict[int, float], float, str]:
    """Returns (forecast per dish, ingredients needed, temperature used, where it came from)."""
    sales, days = load_history(session)

    source = "manual"
    if temp is None:
        temp, source = fetch_max_temp(target), "open-meteo"
    if temp is None:
        recent = [days[d].max_temp_c for d in sorted(days)[-7:]]
        temp, source = sum(recent) / len(recent), "recent average (weather unavailable)"

    day_type = DayType(temp, holiday)
    predicted = {
        dish_id: forecast_dish(dish_sales, days, target, day_type)
        for dish_id, dish_sales in sales.items()
    }

    recipes: dict[int, dict[int, float]] = {}
    for line in session.exec(select(RecipeLine)):
        recipes.setdefault(line.dish_id, {})[line.ingredient_id] = line.quantity
    needed = to_ingredients({i: f.quantity for i, f in predicted.items()}, recipes)
    return predicted, needed, temp, source
