"""Connects the agent to the outside world. Runs every minute from the scheduler.

  1. Send every queued email (orders, price requests, follow-ups).
  2. Read new replies, but only in threads StockPilot started, and hand them to the agent.
  3. Put every approved order in the calendar as a delivery.
  4. Close price requests that waited too long, choosing from the offers received.

Gmail, Calendar and the AI are passed in, so tests use fakes.
"""
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlmodel import Session, col, select

from .ai import AI, AIError
from .google_api import MailItem, strip_quoted
from .models import Incident, PurchaseOrder, Supplier, SupplierMessage
from .orders import expected_lines
from .recovery import choose_supplier, handle_supplier_email, process_email

log = logging.getLogger(__name__)
THREAD_WINDOW = timedelta(days=7)  # stop watching threads older than this


class Mailbox(Protocol):
    def send(self, to: str, subject: str, body: str, thread_id: str | None = None) -> tuple[str, str]: ...

    def thread_messages(self, thread_id: str) -> list[MailItem]: ...


class Calendar(Protocol):
    def put_all_day_event(self, event_id, day, title: str, description: str) -> None: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


# ---- 1. Send -----------------------------------------------------------------------


def send_queued(session: Session, mailbox: Mailbox) -> int:
    sent = 0
    queued = session.exec(
        select(SupplierMessage)
        .where(SupplierMessage.direction == "out", SupplierMessage.status == "queued")
        .order_by(SupplierMessage.id)
    ).all()
    for message in queued:
        supplier = session.get(Supplier, message.supplier_id)
        if supplier.email.endswith(".example"):
            message.status = "skipped"  # demo address that cannot receive mail: set DEMO_INBOX
            session.add(message)
            session.commit()
            continue

        # Mark it first: if we crash right after Gmail accepts it, it is not sent twice.
        message.status = "sending"
        session.add(message)
        session.commit()
        try:
            message.gmail_id, message.thread_id = mailbox.send(
                supplier.email, message.subject, message.body, message.thread_id
            )
            message.status = "sent"
            sent += 1
        except Exception:
            log.exception("Could not send email %s", message.id)
            message.status = "queued"  # try again on the next sync
        session.add(message)
        session.commit()
    return sent


# ---- 2. Read replies ----------------------------------------------------------------


def read_replies(session: Session, mailbox: Mailbox, ai: AI) -> int:
    """Processes new replies in our threads. Returns how many were handled."""
    handled = _retry_failed(session, ai)
    cutoff = _utc_now() - THREAD_WINDOW
    threads = session.exec(
        select(SupplierMessage.thread_id, SupplierMessage.supplier_id)
        .where(
            SupplierMessage.direction == "out",
            col(SupplierMessage.thread_id).is_not(None),
            SupplierMessage.created_at >= cutoff,
        )
        .distinct()
    ).all()

    for thread_id, supplier_id in threads:
        known = set(session.exec(
            select(SupplierMessage.gmail_id).where(SupplierMessage.thread_id == thread_id)
        ).all())
        for item in mailbox.thread_messages(thread_id):
            if item.id in known:
                continue  # one of ours, or a reply we already handled
            known.add(item.id)
            text = strip_quoted(item.body)
            if not text:
                session.add(SupplierMessage(
                    supplier_id=supplier_id, direction="in", subject=item.subject, body="",
                    status="ignored", thread_id=thread_id, gmail_id=item.id,
                ))
                session.commit()
                continue
            try:
                handle_supplier_email(
                    session, ai, supplier_id, item.subject, text, thread_id=thread_id, gmail_id=item.id
                )
                handled += 1
            except AIError as error:
                # Saved as "failed"; retried next time. Stop now if Gemini is down or over its limit.
                log.warning("Gemini could not read email %s: %s", item.id, error)
                return handled
    return handled


def _retry_failed(session: Session, ai: AI) -> int:
    failed = session.exec(
        select(SupplierMessage).where(SupplierMessage.direction == "in", SupplierMessage.status == "failed")
    ).all()
    retried = 0
    for message in failed:
        try:
            process_email(session, ai, message)
            retried += 1
        except AIError:
            break
    return retried


# ---- 3. Calendar ----------------------------------------------------------------------


def delivery_description(session: Session, order: PurchaseOrder) -> str:
    """The event text: what will arrive, and what will not (with its replacement)."""
    lines = expected_lines(session, order)
    arriving = [f"{e.arriving:g} {e.item.unit} {e.item.name}" for e in lines if e.arriving > 0]
    text = "\n".join(arriving) or "Nothing: the supplier cannot deliver this order."
    not_coming = []
    for e in lines:
        if e.missing <= 0:
            continue
        note = f"{e.missing:g} {e.item.unit} {e.item.name}"
        incident = session.exec(
            select(Incident).where(Incident.order_id == order.id, Incident.ingredient_id == e.item.id)
        ).first()
        if incident and incident.replacement_order_id:
            replacement = session.get(PurchaseOrder, incident.replacement_order_id)
            note += f" (replacement: order #{replacement.id} from {session.get(Supplier, replacement.supplier_id).name})"
        not_coming.append(note)
    if not_coming:
        text += "\n\nNot coming: " + "; ".join(not_coming)
    return text + f"\n\nOrder #{order.id}. Added by StockPilot."


def add_deliveries(session: Session, calendar: Calendar) -> int:
    """Creates a delivery event for each approved order, or updates it after a change."""
    added = 0
    orders = session.exec(
        select(PurchaseOrder).where(PurchaseOrder.status == "approved", col(PurchaseOrder.in_calendar).is_(False))
    ).all()
    for order in orders:
        if not order.calendar_event_id:
            # Our own id, saved BEFORE calling Google: a retry reuses it, so no duplicate events.
            order.calendar_event_id = f"sp{uuid.uuid4().hex}"
            session.add(order)
            session.commit()
        supplier = session.get(Supplier, order.supplier_id)
        try:
            calendar.put_all_day_event(
                order.calendar_event_id,
                order.needed_for,
                f"Delivery: {supplier.name}",
                delivery_description(session, order),
            )
        except Exception:
            log.exception("Could not add order %s to the calendar", order.id)
            continue
        order.in_calendar = True
        session.add(order)
        session.commit()
        added += 1
    return added


# ---- 4. Price requests that waited too long --------------------------------------------


def close_expired_quotes(session: Session) -> int:
    wait = timedelta(minutes=float(os.getenv("QUOTE_WAIT_MINUTES", "30")))
    expired = session.exec(
        select(Incident).where(
            Incident.status == "collecting_quotes", Incident.created_at < _utc_now() - wait
        )
    ).all()
    for incident in expired:
        choose_supplier(session, incident)
    return len(expired)
