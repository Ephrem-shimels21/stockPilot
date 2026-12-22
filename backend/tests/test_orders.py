from datetime import date

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Ingredient, PurchaseOrder
from app.orders import create_daily_orders, decide_order, quantity_to_order
from app.seed import seed

DAY = date(2026, 12, 22)


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setenv("AUTO_APPROVE_LIMIT", "50")
    engine = create_engine("sqlite://", poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        seed(db, DAY)
        yield db


def make_orders(session):
    ids = {i.name: i.id for i in session.exec(select(Ingredient))}
    return create_daily_orders(session, DAY, {ids["Chicken"]: 5, ids["Beef"]: 4, ids["Lettuce"]: 3})


def test_rounds_up_to_whole_packs():
    assert quantity_to_order(needed=5, safety_stock=3, stock=4, pack_size=5) == 5
    assert quantity_to_order(needed=9, safety_stock=3, stock=4, pack_size=5) == 10
    assert quantity_to_order(needed=1, safety_stock=1, stock=4, pack_size=5) == 0


def test_large_order_waits_and_small_order_is_automatic(session):
    orders = {o.total: o.status for o in make_orders(session)}
    assert orders == {109.5: "draft", 5.6: "approved"}


def test_planning_twice_creates_no_duplicates(session):
    first = [o.id for o in make_orders(session)]
    second = [o.id for o in make_orders(session)]
    assert first == second
    assert len(session.exec(select(PurchaseOrder)).all()) == 2


def test_an_order_can_only_be_decided_once(session):
    draft = next(o for o in make_orders(session) if o.status == "draft")
    assert decide_order(session, draft.id, "approved") is True
    assert decide_order(session, draft.id, "rejected") is False
    session.refresh(draft)
    assert draft.status == "approved"
    