"""Tests for the invoice check, with a fake Gemini."""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import planning
from app.db import get_session
from app.main import app, get_ai
from app.models import Incident, Ingredient, Invoice, SupplierMessage
from app.invoices import check_invoice, queue_claim
from app.orders import create_daily_orders, decide_order
from app.seed import seed
from fakes import FakeAI

DAY = date(2026, 12, 22)


def billed(item, quantity, unit_price, description=""):
    return {"item": item, "description": description or item, "quantity": quantity, "unit_price": unit_price}


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setattr(planning, "fetch_max_temp", lambda day: 20.0)
    monkeypatch.setenv("AUTO_APPROVE_LIMIT", "50")
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        seed(db, DAY)
        yield db


@pytest.fixture
def meat_order(session):
    """PrimeMeats: 10 kg chicken at $6.20 and 5 kg beef at $9.50, approved."""
    ids = {i.name: i.id for i in session.exec(select(Ingredient))}
    order = next(o for o in create_daily_orders(session, DAY, {ids["Chicken"]: 5, ids["Beef"]: 4}) if o.status == "draft")
    decide_order(session, order.id, "approved")
    return order


def check(session, order, *lines):
    return check_invoice(session, FakeAI({"lines": list(lines)}), order, "invoice text", None)


def test_a_correct_invoice_has_no_findings(session, meat_order):
    invoice = check(session, meat_order, billed("Chicken", 10, 6.2), billed("Beef", 5, 9.5))
    assert invoice.findings == [] and invoice.overcharge == 0 and invoice.billed_total == 109.5


def test_a_price_increase_is_caught(session, meat_order):
    invoice = check(session, meat_order, billed("Chicken", 10, 6.2), billed("Beef", 5, 10.45))
    [finding] = invoice.findings
    assert finding["item"] == "Beef" and "agreed $9.50" in finding["problem"]
    assert invoice.overcharge == 4.75  # 5 kg x $0.95


def test_billing_for_something_that_could_not_be_delivered_is_caught(session, meat_order):
    session.add(Incident(order_id=meat_order.id, ingredient_id=session.exec(
        select(Ingredient).where(Ingredient.name == "Chicken")).one().id,
        missing_quantity=10, impact="", revenue_at_risk=0, status="recommended"))
    session.commit()
    invoice = check(session, meat_order, billed("Chicken", 10, 6.82), billed("Beef", 5, 9.5))
    [finding] = invoice.findings
    # The whole line is wrong, so the (higher) price is not mentioned separately.
    assert finding["problem"] == "Billed 10 kg, but none was delivered (out of stock)."
    assert invoice.overcharge == 68.2 and invoice.expected_total == 47.5


def test_partly_delivered_items_are_billed_only_for_what_arrived(session, meat_order):
    chicken = session.exec(select(Ingredient).where(Ingredient.name == "Chicken")).one()
    session.add(Incident(order_id=meat_order.id, ingredient_id=chicken.id, missing_quantity=4,
                         impact="", revenue_at_risk=0, status="recommended"))
    session.commit()
    invoice = check(session, meat_order, billed("Chicken", 10, 6.2), billed("Beef", 5, 9.5))
    [finding] = invoice.findings
    assert "only 6 kg could be delivered" in finding["problem"]
    assert invoice.overcharge == 24.8  # 4 kg x $6.20


def test_extra_quantity_unordered_items_and_missing_lines(session, meat_order):
    invoice = check(session, meat_order, billed("Chicken", 12, 6.2), billed("Other", 2, 3.0, "Delivery fee"))
    problems = {f["item"]: f for f in invoice.findings}
    assert problems["Chicken"]["extra_cost"] == 12.4  # 2 kg too many
    assert problems["Delivery fee"]["extra_cost"] == 6.0
    assert problems["Beef"]["extra_cost"] == 0 and "Not on the invoice" in problems["Beef"]["problem"]
    assert invoice.overcharge == 18.4


def test_a_claim_email_is_queued_once_in_the_order_thread(session, meat_order):
    order_email = session.exec(select(SupplierMessage).where(SupplierMessage.order_id == meat_order.id)).one()
    order_email.thread_id = "t-order"
    session.add(order_email)
    session.commit()
    invoice = check(session, meat_order, billed("Chicken", 10, 6.2), billed("Beef", 5, 10.45))

    assert queue_claim(session, invoice) is True
    assert queue_claim(session, invoice) is False  # never twice
    claim = session.exec(select(SupplierMessage).where(SupplierMessage.subject.contains("correction"))).one()
    assert claim.thread_id == "t-order" and "$4.75" in claim.body and claim.status == "queued"


def test_no_claim_when_nothing_is_wrong(session, meat_order):
    invoice = check(session, meat_order, billed("Chicken", 10, 6.2), billed("Beef", 5, 9.5))
    assert queue_claim(session, invoice) is False


def test_api_checks_a_photo_and_validates_input(session, meat_order):
    ai = FakeAI({"lines": [billed("Chicken", 10, 6.2), billed("Beef", 5, 10.45)]})
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_ai] = lambda: ai
    try:
        client = TestClient(app)
        url = f"/api/orders/{meat_order.id}/invoice"
        photo = {"file_base64": "aGVsbG8=", "mime_type": "image/png"}  # base64 of "hello"
        response = client.post(url, json=photo)
        assert response.status_code == 200 and response.json()["overcharge"] == 4.75
        assert ai.attachments[0] == (b"hello", "image/png")  # the photo reached Gemini

        assert client.post(url, json={"text": "  "}).status_code == 422  # nothing to read
        assert client.post(url, json={"file_base64": "aGVsbG8=", "mime_type": "text/html"}).status_code == 422
        assert client.post(url, json={"file_base64": "not base64!", "mime_type": "image/png"}).status_code == 422
        assert client.post("/api/orders/999/invoice", json={"text": "x"}).status_code == 404

        order = next(o for o in client.get("/api/orders").json() if o["id"] == meat_order.id)
        assert order["invoice"]["overcharge"] == 4.75
        invoice_id = order["invoice"]["id"]
        assert client.post(f"/api/invoices/{invoice_id}/claim").status_code == 200
        assert client.post(f"/api/invoices/{invoice_id}/claim").status_code == 409
    finally:
        app.dependency_overrides.clear()
    assert session.exec(select(Invoice)).one().claim_sent is True
