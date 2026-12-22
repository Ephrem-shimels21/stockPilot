"""Creates a demo restaurant with 120 days of SIMULATED sales.

Run:  python -m app.seed      (deletes and recreates the demo data)
"""
import os
import random
from datetime import date, timedelta

from sqlmodel import Session, SQLModel

from .db import create_tables, engine
from .models import DailySales, DayInfo, Dish, Ingredient, RecipeLine, Supplier, SupplierPrice

HISTORY_DAYS = 120
WEEKDAY_BUSYNESS = [0.75, 0.8, 0.9, 1.0, 1.35, 1.5, 1.1]  # Monday..Sunday

SUPPLIERS = ["FreshFarm", "PrimeMeats", "CityWholesale"]


def supplier_email(name: str) -> str:
    """With DEMO_INBOX=you@gmail.com, suppliers become you+freshfarm@gmail.com and so on:
    every email lands in your own inbox, so you can play the suppliers.
    Without it, .example addresses are used, which can never receive mail."""
    inbox = os.getenv("DEMO_INBOX", "").strip()
    if "@" not in inbox:
        return f"orders@{name.lower()}.example"
    local, domain = inbox.split("@", 1)
    return f"{local}+{name.lower()}@{domain}"

# name: (unit, stock, safety stock, pack size, {supplier: price}); first supplier is preferred
INGREDIENTS = {
    "Chicken": ("kg", 2, 3, 5, {"PrimeMeats": 6.20, "CityWholesale": 6.90, "FreshFarm": 7.40}),
    "Beef": ("kg", 4, 3, 5, {"PrimeMeats": 9.50, "CityWholesale": 10.40}),
    "Burger buns": ("pcs", 60, 20, 24, {"CityWholesale": 0.35}),
    "Lettuce": ("kg", 3, 1, 2, {"FreshFarm": 2.80, "CityWholesale": 3.30}),
    "Tomatoes": ("kg", 6, 2, 5, {"FreshFarm": 2.20, "CityWholesale": 2.60}),
    "Cheese": ("kg", 4, 1, 1, {"CityWholesale": 8.00}),
    "Pasta": ("kg", 10, 3, 5, {"CityWholesale": 1.60}),
    "Lemons": ("kg", 4, 1, 2, {"FreshFarm": 1.90, "CityWholesale": 2.30}),
}

# name: (price, normal daily sales, hot-day effect, holiday effect, recipe per portion)
DISHES = {
    "Beef burger": (12.0, 30, 1.00, 1.25, {"Beef": 0.15, "Burger buns": 1, "Lettuce": 0.02, "Tomatoes": 0.04, "Cheese": 0.03}),
    "Chicken burger": (11.0, 24, 1.00, 1.25, {"Chicken": 0.15, "Burger buns": 1, "Lettuce": 0.02, "Tomatoes": 0.04}),
    "Chicken salad": (10.0, 18, 1.35, 0.90, {"Chicken": 0.12, "Lettuce": 0.10, "Tomatoes": 0.08}),
    "Tomato pasta": (9.5, 22, 0.80, 1.10, {"Pasta": 0.12, "Tomatoes": 0.15, "Cheese": 0.02}),
    "Lemonade": (4.0, 35, 1.50, 1.15, {"Lemons": 0.08}),
}


def seed(session: Session, today: date, random_seed: int = 7) -> None:
    rng = random.Random(random_seed)  # fixed seed: same demo every time

    suppliers = {name: Supplier(name=name, email=supplier_email(name)) for name in SUPPLIERS}
    ingredients = {
        name: Ingredient(name=name, unit=unit, stock=stock, safety_stock=safety, pack_size=pack)
        for name, (unit, stock, safety, pack, _) in INGREDIENTS.items()
    }
    dishes = {name: Dish(name=name, price=spec[0]) for name, spec in DISHES.items()}
    session.add_all([*suppliers.values(), *ingredients.values(), *dishes.values()])
    session.flush()  # assigns the ids used below

    for name, (*_, prices) in INGREDIENTS.items():
        for position, (supplier, price) in enumerate(prices.items()):
            session.add(SupplierPrice(
                supplier_id=suppliers[supplier].id, ingredient_id=ingredients[name].id,
                unit_price=price, preferred=position == 0,
            ))
    for name, (*_, recipe) in DISHES.items():
        for ingredient, quantity in recipe.items():
            session.add(RecipeLine(
                dish_id=dishes[name].id, ingredient_id=ingredients[ingredient].id, quantity=quantity,
            ))

    for days_ago in range(HISTORY_DAYS, 0, -1):
        day = today - timedelta(days=days_ago)
        temperature = round(rng.uniform(17, 34), 1)
        holiday = rng.random() < 0.05
        session.add(DayInfo(day=day, max_temp_c=temperature, is_holiday=holiday))
        for name, (_, normal, hot_effect, holiday_effect, _) in DISHES.items():
            expected = normal * WEEKDAY_BUSYNESS[day.weekday()]
            expected *= hot_effect if temperature >= 28 else 1
            expected *= holiday_effect if holiday else 1
            sold = max(0, round(rng.gauss(expected, expected * 0.12)))  # random daily variation
            session.add(DailySales(day=day, dish_id=dishes[name].id, quantity=sold))
    session.commit()


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    create_tables()
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        seed(db, date.today())
    print("Demo restaurant created.")
