"""Supplier recovery agent.

When a supplier says it cannot deliver part of an order:
  1. Gemini reads the email and says which items are missing.
  2. Python works out which dishes are at risk and how much revenue that is.
  3. Every other supplier of that item gets an email asking for a quote.
  4. Gemini reads each answer: a price, or "we can't". A "yes" without a
     price gets one follow-up email asking for the price.
  5. When every answer is in (or the manager says "decide now"), Python picks
     the cheapest offer and prepares a replacement order.
  6. The manager approves that order with the normal Approve button.

Replies from Gmail are matched to the right order or price request by their
email thread. Emails typed into the dashboard have no thread, so for those we
take the supplier's open price request, else their latest sent order.

The AI only reads text. Every decision is a plain rule that can be tested.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from .ai import AI, AIError, find_missing_items, read_quote
from .models import (
    Dish, Incident, Ingredient, OrderLine, PurchaseOrder, Quote, RecipeLine, Supplier, SupplierMessage, SupplierPrice,
)
from .orders import quantity_to_order
from .planning import predict

# Quotes we are still waiting on.
WAITING = ("requested", "price_asked")


@dataclass
class EmailResult:
    message: SupplierMessage
    incidents: list[Incident] = field(default_factory=list)


def handle_supplier_email(
    session: Session,
    ai: AI,
    supplier_id: int,
    subject: str,
    body: str,
    *,
    thread_id: str | None = None,
    gmail_id: str | None = None,
) -> EmailResult:
    """Entry point for every email a supplier sends us (from Gmail or the dashboard)."""
    if session.get(Supplier, supplier_id) is None:
        raise LookupError(f"Supplier {supplier_id} not found")

    # Save the email first, so nothing is lost if Gemini fails.
    message = SupplierMessage(
        supplier_id=supplier_id, direction="in", subject=subject, body=body, status="new",
        thread_id=thread_id, gmail_id=gmail_id,
    )
    session.add(message)
    session.commit()
    return process_email(session, ai, message)


def process_email(session: Session, ai: AI, message: SupplierMessage) -> EmailResult:
    """Works out what a saved email answers and acts on it. Safe to retry after a failure."""
    message.status = "new"
    result = EmailResult(message)
    try:
        about = _what_it_answers(session, message)
        if isinstance(about, Quote):
            result.incidents.append(_record_quote(session, ai, about, message))
        elif isinstance(about, PurchaseOrder):
            result.incidents.extend(_open_incidents(session, ai, about, message))
        else:
            message.status = "unmatched"
    except AIError:
        message.status = "failed"
        session.add(message)
        session.commit()
        raise

    if message.status == "new":
        message.status = "handled"
    session.add(message)
    session.commit()
    return result


def _what_it_answers(session: Session, message: SupplierMessage) -> Quote | PurchaseOrder | None:
    """Finds the price request or order this email replies to."""
    if message.thread_id:
        # Gmail reply: our own email in the same thread says exactly what it is about.
        ours = session.exec(
            select(SupplierMessage)
            .where(SupplierMessage.thread_id == message.thread_id, SupplierMessage.direction == "out")
            .order_by(col(SupplierMessage.id).desc())
        ).first()
        if ours is None:
            return None
        if ours.incident_id:
            quote = session.get(Quote, (ours.incident_id, message.supplier_id))
            incident = session.get(Incident, ours.incident_id)
            waiting = quote and quote.status in WAITING and incident.status == "collecting_quotes"
            return quote if waiting else None
        return session.get(PurchaseOrder, ours.order_id) if ours.order_id else None

    # Typed into the dashboard, so there is no thread: we only ever talk to a supplier
    # about one thing at a time, so take an open price request first, else their latest order.
    return _waiting_quote(session, message.supplier_id) or _latest_sent_order(session, message.supplier_id)


# ---- Step 1-3: a supplier cannot deliver ------------------------------------


def _latest_sent_order(session: Session, supplier_id: int) -> PurchaseOrder | None:
    query = (
        select(PurchaseOrder)
        .where(PurchaseOrder.supplier_id == supplier_id, PurchaseOrder.status == "approved")
        .order_by(col(PurchaseOrder.id).desc())
    )
    return session.exec(query).first()


def _open_incidents(
    session: Session, ai: AI, order: PurchaseOrder, message: SupplierMessage
) -> list[Incident]:
    lines = session.exec(
        select(OrderLine, Ingredient)
        .where(OrderLine.ingredient_id == Ingredient.id, OrderLine.order_id == order.id)
    ).all()
    ordered = {item.name: line.quantity for line, item in lines}
    missing = find_missing_items(ai, message.body, ordered)

    incidents = []
    for line, ingredient in lines:
        if ingredient.name not in missing:
            continue
        existing = session.exec(
            select(Incident).where(Incident.order_id == order.id, Incident.ingredient_id == ingredient.id)
        ).first()
        if existing:  # the same news arrived twice
            incidents.append(existing)
            continue

        missing_quantity = missing[ingredient.name]
        arriving = line.quantity - missing_quantity
        revenue_at_risk, impact = assess_impact(session, ingredient, arriving, order.needed_for)
        incident = Incident(
            order_id=order.id, ingredient_id=ingredient.id, missing_quantity=missing_quantity,
            impact=impact, revenue_at_risk=revenue_at_risk,
        )
        session.add(incident)
        session.flush()  # gives the incident its id
        _request_quotes(session, incident, ingredient, order)
        incidents.append(incident)
        order.in_calendar = False  # the delivery event is out of date: the next sync updates it
        session.add(order)

    message.incident_id = incidents[0].id if incidents else None
    session.commit()
    return incidents


def assess_impact(session: Session, ingredient: Ingredient, arriving: float, day: date) -> tuple[float, str]:
    """Estimates what we lose if we do nothing.

    If stock plus what still arrives covers 40% of tomorrow's need, we assume 60%
    of the dishes using that ingredient cannot be made.
    """
    predicted, needed, _, _ = predict(session, day)
    need = needed.get(ingredient.id, 0)
    available = ingredient.stock + arriving
    covered = 1.0 if need <= 0 else min(1.0, available / need)

    revenue = 0.0
    dishes = []
    for dish in session.exec(
        select(Dish).join(RecipeLine).where(RecipeLine.ingredient_id == ingredient.id).order_by(Dish.name)
    ):
        portions = predicted[dish.id].quantity * (1 - covered) if dish.id in predicted else 0
        if round(portions) > 0:
            dishes.append(f"{round(portions)} {dish.name}")
            revenue += portions * dish.price

    if not dishes:
        return 0.0, f"Stock still covers the {ingredient.name.lower()} needed on {day:%A}."
    summary = (
        f"Without it we can cover {covered:.0%} of the {ingredient.name.lower()} needed on {day:%A}. "
        f"At risk: about {', '.join(dishes)} (${revenue:,.0f})."
    )
    return round(revenue, 2), summary


def _request_quotes(session: Session, incident: Incident, ingredient: Ingredient, order: PurchaseOrder) -> None:
    """Queues a price request to every other supplier of the ingredient."""
    alternatives = session.exec(
        select(SupplierPrice).where(
            SupplierPrice.ingredient_id == ingredient.id, SupplierPrice.supplier_id != order.supplier_id
        )
    ).all()
    if not alternatives:
        incident.status = "no_alternative"
        return

    for alternative in alternatives:
        session.add(Quote(incident_id=incident.id, supplier_id=alternative.supplier_id))
        session.add(SupplierMessage(
            supplier_id=alternative.supplier_id,
            direction="out",
            status="queued",
            incident_id=incident.id,
            subject=f"Price request: {incident.missing_quantity:g} {ingredient.unit} {ingredient.name}",
            body=(
                f"Hello,\n\nCould you deliver {incident.missing_quantity:g} {ingredient.unit} of "
                f"{ingredient.name} on {order.needed_for:%A %d %B}?\n"
                f"Please reply with your price per {ingredient.unit}, or let us know if you can't.\n\n"
                "Thank you,\nStockPilot (on behalf of the restaurant)"
            ),
        ))


# ---- Step 4-6: other suppliers answer ----------------------------------------


def _waiting_quote(session: Session, supplier_id: int) -> Quote | None:
    query = (
        select(Quote)
        .join(Incident)
        .where(
            Quote.supplier_id == supplier_id,
            col(Quote.status).in_(WAITING),
            Incident.status == "collecting_quotes",
        )
        .order_by(Incident.id)
    )
    return session.exec(query).first()


def _record_quote(session: Session, ai: AI, quote: Quote, message: SupplierMessage) -> Incident:
    incident = session.get(Incident, quote.incident_id)
    ingredient = session.get(Ingredient, incident.ingredient_id)
    can_supply, price = read_quote(ai, message.body, ingredient.name, ingredient.unit)

    if not can_supply:
        quote.status = "declined"
    elif price is not None:
        quote.status, quote.unit_price = "offered", price
    elif quote.status == "requested":
        quote.status = "price_asked"  # they said yes but gave no price: ask once
        _ask_for_price(session, incident, ingredient, quote.supplier_id, message.thread_id)
    else:
        quote.status = "no_price"  # asked already, still no price: never buy blind
    message.incident_id = incident.id
    session.add(quote)
    session.commit()

    quotes = session.exec(select(Quote).where(Quote.incident_id == incident.id)).all()
    if all(q.status not in WAITING for q in quotes):
        choose_supplier(session, incident)
    return incident


def _ask_for_price(
    session: Session, incident: Incident, ingredient: Ingredient, supplier_id: int, thread_id: str | None
) -> None:
    session.add(SupplierMessage(
        supplier_id=supplier_id,
        direction="out",
        status="queued",
        incident_id=incident.id,
        thread_id=thread_id,  # reply in the supplier's thread, so their answer stays matched
        subject=f"Re: Price request: {incident.missing_quantity:g} {ingredient.unit} {ingredient.name}",
        body=(
            f"Thank you! Could you tell us your price per {ingredient.unit} for the "
            f"{incident.missing_quantity:g} {ingredient.unit} of {ingredient.name}?\n\n"
            "Thank you,\nStockPilot (on behalf of the restaurant)"
        ),
    ))


def choose_supplier(session: Session, incident: Incident) -> Incident:
    """Picks the cheapest offer and prepares a replacement order for approval.

    Safe to call more than once: a decided incident is returned unchanged.
    """
    if incident.status != "collecting_quotes":
        return incident

    offers = session.exec(
        select(Quote).where(Quote.incident_id == incident.id, Quote.status == "offered")
    ).all()
    if not offers:
        incident.status = "no_offer"
        session.add(incident)
        session.commit()
        return incident

    best = min(offers, key=lambda q: q.unit_price)
    ingredient = session.get(Ingredient, incident.ingredient_id)
    original = session.get(PurchaseOrder, incident.order_id)
    usual = session.exec(
        select(OrderLine).where(OrderLine.order_id == original.id, OrderLine.ingredient_id == ingredient.id)
    ).one()
    quantity = quantity_to_order(incident.missing_quantity, 0, 0, ingredient.pack_size)
    difference = best.unit_price - usual.unit_price

    try:
        order = PurchaseOrder(
            key=f"recovery:{incident.id}",  # unique, so a replacement is never created twice
            supplier_id=best.supplier_id,
            needed_for=original.needed_for,
            total=round(quantity * best.unit_price, 2),
            status="draft",  # a surprise purchase always waits for the manager
        )
        session.add(order)
        session.flush()
        session.add(OrderLine(
            order_id=order.id,
            ingredient_id=ingredient.id,
            quantity=quantity,
            unit_price=best.unit_price,
            reason=(
                f"Replaces {incident.missing_quantity:g} {ingredient.unit} the usual supplier cannot deliver. "
                f"Cheapest of {len(offers)} offer(s): ${best.unit_price:.2f}/{ingredient.unit} "
                f"({difference:+.2f} vs usual ${usual.unit_price:.2f})."
            ),
        ))
        incident.status = "recommended"
        incident.replacement_order_id = order.id
        original.in_calendar = False  # its delivery event can now name the replacement
        session.add_all([incident, original])
        session.commit()
    except IntegrityError:
        session.rollback()  # another request decided first
        session.refresh(incident)
    return incident
