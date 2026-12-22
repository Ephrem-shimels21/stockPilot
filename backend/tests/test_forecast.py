from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.db import get_session
from app.forecast import DayType, backtest, forecast_dish, to_ingredients
from app.main import app
from app.planning import load_history
from app.seed import seed

START = date(2026, 1, 5)  # a Monday
NORMAL, HOT = DayType(20), DayType(32)


def history(length=56, hot_every=None):
    days = {
        START + timedelta(days=i): HOT if hot_every and i % hot_every == 0 else NORMAL
        for i in range(length)
    }
    return {d: 20 if t.is_hot else 10 for d, t in days.items()}, days


def test_steady_sales_predict_the_same():
    sales, days = history()
    result = forecast_dish(sales, days, START + timedelta(days=56), NORMAL)
    assert result.quantity == pytest.approx(10)


def test_learns_that_hot_days_sell_more():
    sales, days = history(hot_every=5)
    target = START + timedelta(days=56)
    assert forecast_dish(sales, days, target, HOT).quantity > 1.5 * forecast_dish(sales, days, target, NORMAL).quantity


def test_never_uses_the_future():
    sales, days = history()
    target = START + timedelta(days=30)
    before = forecast_dish(sales, days, target, NORMAL).quantity
    changed = {d: (999 if d >= target else q) for d, q in sales.items()}
    assert forecast_dish(changed, days, target, NORMAL).quantity == before


def test_no_history_gives_zero():
    assert forecast_dish({}, {}, START, HOT).quantity == 0


def test_dishes_become_ingredients():
    needed = to_ingredients({1: 20, 2: 10}, {1: {7: 0.15}, 2: {7: 0.1, 8: 1}})
    assert needed == pytest.approx({7: 4.0, 8: 10})


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


@pytest.mark.parametrize("random_seed", range(5))
def test_beats_the_simple_guess_on_demo_data(session, random_seed):
    seed(session, date(2026, 12, 21), random_seed)
    result = backtest(*load_history(session))
    assert result["forecast_error"] < result["simple_guess_error"]


def test_api(session):
    app.dependency_overrides[get_session] = lambda: session
    try:
        client = TestClient(app)
        assert client.get("/api/forecast?temp=33").status_code == 409  # empty database
        seed(session, date.today())
        hot, mild = (client.get(f"/api/forecast?temp={t}").json() for t in (33, 20))
    finally:
        app.dependency_overrides.clear()
    lemonade = lambda r: next(d["expected_sales"] for d in r["dishes"] if d["name"] == "Lemonade")
    assert lemonade(hot) > lemonade(mild)
    assert len(hot["ingredients"]) == 8
