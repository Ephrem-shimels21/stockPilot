"""Tests for the Gmail / Calendar sync and the background jobs, using fakes."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import google_api, jobs, planning
from app.ai import AIError
from app.db import get_session
from app.google_api import _plain_text, strip_quoted
from app.main import app
from app.models import Incident, Ingredient, PurchaseOrder, Quote, Supplier, SupplierMessage
from app.orders import create_daily_orders, decide_order
from app.recovery import choose_supplier
from app.seed import seed
from app.sync import add_deliveries, close_expired_quotes, delivery_description, read_replies, send_queued
from fakes import FakeAI, FakeCalendar, FakeMailbox

DAY = date(2026, 12, 22)
NO_CHICKEN = {"unavailable": [{"item": "Chicken", "quantity_available": 0, "evidence": "no chicken"}]}
ALL_GOOD = {"unavailable": []}


@pytest.fixture
def engine():
    return create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})


@pytest.fixture
def session(engine, monkeypatch):
    monkeypatch.setattr(planning, "fetch_max_temp", lambda day: 20.0)
    monkeypatch.setenv("AUTO_APPROVE_LIMIT", "50")
    monkeypatch.setenv("DEMO_INBOX", "chef@example.com")  # suppliers become chef+name@example.com
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        seed(db, DAY)
        yield db


def plan_and_approve(session):
    """Meat order (needs approval) plus an automatic burger-bun order from CityWholesale."""
    ids = {i.name: i.id for i in session.exec(select(Ingredient))}
    orders = create_daily_orders(session, DAY, {ids["Chicken"]: 5, ids["Beef"]: 4, ids["Burger buns"]: 50})
    meat = next(o for o in orders if o.status == "draft")
    decide_order(session, meat.id, "approved")
    return meat


def thread_of(session, **where):
    query = select(SupplierMessage).where(SupplierMessage.direction == "out")
    for field, value in where.items():
        query = query.where(getattr(SupplierMessage, field) == value)
    return session.exec(query).first().thread_id


def supplier(session, name):
    return session.exec(select(Supplier).where(Supplier.name == name)).one()


# ---- Sending ------------------------------------------------------------------------


def test_approved_orders_are_emailed_to_the_supplier(session):
    meat = plan_and_approve(session)
    mailbox = FakeMailbox()
    assert send_queued(session, mailbox) == 2  # the meat order and the automatic bun order

    to, subject, body, _ = next(m for m in mailbox.sent if "Chicken" in m[2])
    assert to == "chef+primemeats@example.com"
    assert subject.startswith(f"Order #{meat.id}")
    assert "10 kg Chicken" in body
    message = session.exec(select(SupplierMessage).where(SupplierMessage.order_id == meat.id)).one()
    assert message.status == "sent" and message.thread_id and message.gmail_id
    assert send_queued(session, mailbox) == 0  # nothing is sent twice


def test_demo_addresses_that_cannot_receive_mail_are_skipped(session, monkeypatch):
    for s in session.exec(select(Supplier)):
        s.email = f"orders@{s.name.lower()}.example"
        session.add(s)
    session.commit()
    plan_and_approve(session)
    mailbox = FakeMailbox()
    assert send_queued(session, mailbox) == 0 and mailbox.sent == []
    assert {m.status for m in session.exec(select(SupplierMessage))} == {"skipped"}


def test_a_failed_send_is_retried_later(session):
    plan_and_approve(session)

    class BrokenMailbox(FakeMailbox):
        def send(self, *args, **kwargs):
            raise ConnectionError("Gmail down")

    assert send_queued(session, BrokenMailbox()) == 0
    assert {m.status for m in session.exec(select(SupplierMessage))} == {"queued"}
    assert send_queued(session, FakeMailbox()) == 2


# ---- Reading replies ------------------------------------------------------------------


def test_full_recovery_by_email(session):
    meat = plan_and_approve(session)
    mailbox = FakeMailbox()
    send_queued(session, mailbox)

    # PrimeMeats replies in the order thread.
    mailbox.reply(thread_of(session, order_id=meat.id), "Sorry, no chicken tomorrow.")
    ai = FakeAI(NO_CHICKEN)
    assert read_replies(session, mailbox, ai) == 1
    assert "Please deliver" not in ai.prompts[0]  # quoted text is removed before Gemini sees it
    incident = session.exec(select(Incident)).one()

    # Price requests go out; each supplier answers in its own thread.
    assert send_queued(session, mailbox) == 2
    mailbox.reply(thread_of(session, incident_id=incident.id, supplier_id=supplier(session, "FreshFarm").id), "No, sorry")
    mailbox.reply(thread_of(session, incident_id=incident.id, supplier_id=supplier(session, "CityWholesale").id), "7.20 a kilo")
    read_replies(session, mailbox, FakeAI({"can_supply": False, "unit_price": None}, {"can_supply": True, "unit_price": 7.2}))

    session.refresh(incident)
    assert incident.status == "recommended"
    assert session.get(PurchaseOrder, incident.replacement_order_id).total == 72.0


def test_replies_are_matched_by_thread_not_by_guessing(session):
    meat = plan_and_approve(session)
    mailbox = FakeMailbox()
    send_queued(session, mailbox)
    mailbox.reply(thread_of(session, order_id=meat.id), "Sorry, no chicken tomorrow.")
    read_replies(session, mailbox, FakeAI(NO_CHICKEN))
    send_queued(session, mailbox)

    # CityWholesale has an open price request, but replies in its BUN ORDER thread.
    city = supplier(session, "CityWholesale")
    bun_order = session.exec(
        select(PurchaseOrder).where(PurchaseOrder.supplier_id == city.id, PurchaseOrder.status == "approved")
    ).one()
    mailbox.reply(thread_of(session, order_id=bun_order.id), "Buns confirmed for tomorrow.")
    ai = FakeAI(ALL_GOOD)
    read_replies(session, mailbox, ai)

    assert "Burger buns" in ai.prompts[0]  # read as a reply about the bun order...
    quote_status = session.exec(select(Incident)).one()
    assert quote_status.status == "collecting_quotes"  # ...so the price request is still open


def test_each_reply_is_handled_once(session):
    meat = plan_and_approve(session)
    mailbox = FakeMailbox()
    send_queued(session, mailbox)
    mailbox.reply(thread_of(session, order_id=meat.id), "All fine, see you tomorrow.")
    assert read_replies(session, mailbox, FakeAI(ALL_GOOD)) == 1
    assert read_replies(session, mailbox, FakeAI()) == 0  # FakeAI() would fail if asked again


def test_a_reply_gemini_could_not_read_is_retried(session):
    meat = plan_and_approve(session)
    mailbox = FakeMailbox()
    send_queued(session, mailbox)
    mailbox.reply(thread_of(session, order_id=meat.id), "Sorry, no chicken tomorrow.")

    assert read_replies(session, mailbox, FakeAI(AIError("limit reached"))) == 0
    assert read_replies(session, mailbox, FakeAI(NO_CHICKEN)) == 1
    assert session.exec(select(Incident)).one().missing_quantity == 10


# ---- Calendar and deadlines -----------------------------------------------------------


def test_each_approved_order_gets_one_calendar_event(session):
    plan_and_approve(session)
    calendar = FakeCalendar(fail_times=1)
    assert add_deliveries(session, calendar) == 1  # first order failed, second succeeded
    assert add_deliveries(session, calendar) == 1  # the failed one is retried
    assert add_deliveries(session, calendar) == 0
    assert len(calendar.events) == 2
    day, title, description = next(e for e in calendar.events.values() if "PrimeMeats" in e[1])
    assert day == DAY and "10 kg Chicken" in description


def test_a_calendar_retry_reuses_the_same_event_id(session):
    plan_and_approve(session)
    add_deliveries(session, FakeCalendar(fail_times=99))
    first_ids = {o.calendar_event_id for o in session.exec(select(PurchaseOrder))}
    calendar = FakeCalendar()
    add_deliveries(session, calendar)
    assert set(calendar.events) == first_ids - {None}


def test_slow_suppliers_do_not_block_a_decision(session, monkeypatch):
    meat = plan_and_approve(session)
    mailbox = FakeMailbox()
    send_queued(session, mailbox)
    mailbox.reply(thread_of(session, order_id=meat.id), "Sorry, no chicken tomorrow.")
    read_replies(session, mailbox, FakeAI(NO_CHICKEN))

    monkeypatch.setenv("QUOTE_WAIT_MINUTES", "30")
    assert close_expired_quotes(session) == 0  # just opened: keep waiting
    monkeypatch.setenv("QUOTE_WAIT_MINUTES", "-1")
    assert close_expired_quotes(session) == 1
    assert session.exec(select(Incident)).one().status == "no_offer"  # nobody answered


# ---- Email text -------------------------------------------------------------------------


@pytest.mark.parametrize("reply", [
    "Sorry, no chicken.\n\nOn Tue, 22 Dec 2026 at 13:13, StockPilot <a@b.com> wrote:\n> Order",
    "Sorry, no chicken.\nOn Tue, 22 Dec 2026 at 13:13, StockPilot\n<a@b.com> wrote:\n> Order",
    "Sorry, no chicken.\n> Order",
    "Sorry, no chicken.\n-----Original Message-----\nOrder",
])
def test_quoted_text_is_removed(reply):
    assert strip_quoted(reply) == "Sorry, no chicken."


def test_plain_text_is_found_inside_nested_parts():
    import base64

    encode = lambda text: base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")
    payload = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/html", "body": {"data": encode("<p>html</p>")}},
            {"mimeType": "text/plain", "body": {"data": encode("plain text")}},
        ]},
    ]}
    assert _plain_text(payload) == "plain text"


# ---- Jobs and status ---------------------------------------------------------------------


def test_sync_job_reports_when_google_is_not_connected(session, engine, monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "engine", engine)
    monkeypatch.setattr(google_api, "TOKEN_FILE", tmp_path / "missing-token.json")
    run = jobs.run_job("sync")
    assert run.ok and "Google not connected" in run.summary


def test_plan_job_creates_tomorrows_orders(session, engine, monkeypatch):
    monkeypatch.setattr(jobs, "engine", engine)
    run = jobs.run_job("plan")
    assert run.ok and "order(s)" in run.summary
    assert session.exec(select(PurchaseOrder)).first().needed_for == date.today() + timedelta(days=1)


def test_a_job_cannot_run_twice_at_once(monkeypatch):
    jobs._locks["plan"].acquire()
    try:
        with pytest.raises(jobs.JobBusy):
            jobs.run_job("plan")
    finally:
        jobs._locks["plan"].release()


def test_status_and_run_now_api(session, engine, monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "engine", engine)
    monkeypatch.setattr(google_api, "TOKEN_FILE", tmp_path / "missing-token.json")
    app.dependency_overrides[get_session] = lambda: session
    try:
        client = TestClient(app)
        assert client.post("/api/jobs/sync/run").json()["ok"] is True
        assert client.post("/api/jobs/nope/run").status_code == 404
        status = client.get("/api/status").json()
    finally:
        app.dependency_overrides.clear()
    assert status["google_connected"] is False
    assert "Google not connected" in status["jobs"]["sync"]["summary"]
    assert status["jobs"]["plan"] is None


# ---- Keeping the calendar and totals true after a problem -------------------------------


def test_a_problem_updates_the_delivery_event_and_the_expected_total(session):
    meat = plan_and_approve(session)
    mailbox, calendar = FakeMailbox(), FakeCalendar()
    send_queued(session, mailbox)
    add_deliveries(session, calendar)
    event_id = session.get(PurchaseOrder, meat.id).calendar_event_id
    assert "10 kg Chicken" in calendar.events[event_id][2]

    mailbox.reply(thread_of(session, order_id=meat.id), "Sorry, no chicken tomorrow.")
    read_replies(session, mailbox, FakeAI(NO_CHICKEN))
    assert add_deliveries(session, calendar) == 1  # the same event is rewritten...
    assert len(calendar.events) == 2  # ...not duplicated (meat + buns)

    description = calendar.events[event_id][2]
    assert description.startswith("5 kg Beef")
    assert "Not coming: 10 kg Chicken" in description

    app.dependency_overrides[get_session] = lambda: session
    try:
        order = next(o for o in TestClient(app).get("/api/orders").json() if o["id"] == meat.id)
    finally:
        app.dependency_overrides.clear()
    assert order["total"] == 109.5  # what was ordered stays on record
    assert order["expected_total"] == 47.5  # only the beef will arrive


def test_the_event_names_the_replacement_once_it_exists(session):
    meat = plan_and_approve(session)
    mailbox = FakeMailbox()
    send_queued(session, mailbox)
    mailbox.reply(thread_of(session, order_id=meat.id), "Sorry, no chicken tomorrow.")
    read_replies(session, mailbox, FakeAI(NO_CHICKEN))
    incident = session.exec(select(Incident)).one()
    for quote in session.exec(select(Quote)):
        quote.status, quote.unit_price = "offered", 7.0
        session.add(quote)
    session.commit()
    choose_supplier(session, incident)

    assert session.get(PurchaseOrder, meat.id).in_calendar is False  # queued for an event update
    assert f"replacement: order #{incident.replacement_order_id} from" in delivery_description(session, meat)
