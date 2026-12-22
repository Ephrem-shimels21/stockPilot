"""Turns the forecast into purchase orders and controls who approves them."""
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from .models import Incident, Ingredient, OrderLine, PurchaseOrder, Supplier, SupplierMessage, SupplierPrice


def quantity_to_order(needed: float, safety_stock: float, stock: float, pack_size: float) -> float:
    missing = needed + safety_stock - stock
    if missing <= 0:
        return 0
    return math.ceil(missing / pack_size) * pack_size


def can_auto_approve(total: float) -> bool:
    return total <= float(os.getenv("AUTO_APPROVE_LIMIT", "50"))

def daily_orders(session: Session, day: date) -> list[PurchaseOrder]:
    query = select(PurchaseOrder).where(col(PurchaseOrder.key).startswith(f"daily:{day}:"))
    return list(session.exec(query))


def create_daily_orders(session: Session, day: date, needed: Mapping[int, float]) -> list[PurchaseOrder]:
    existing = daily_orders(session, day)
    if existing:
        return existing

    # 1. Work out what is missing, grouped by each ingredient's preferred supplier.
    lines_by_supplier: dict[int, list[OrderLine]] = {}
    query = (
        select(Ingredient, SupplierPrice)
        .where(SupplierPrice.ingredient_id == Ingredient.id)
        .where(SupplierPrice.preferred)
    )
    for item, price in session.exec(query):
        need = needed.get(item.id, 0)
        quantity = quantity_to_order(need, item.safety_stock, item.stock, item.pack_size)
        if quantity == 0:
            continue
        lines_by_supplier.setdefault(price.supplier_id, []).append(OrderLine(
            ingredient_id=item.id,
            quantity=quantity,
            unit_price=price.unit_price,
            reason=(
                f"Need {need:.1f} + keep {item.safety_stock:g} - have {item.stock:g} {item.unit}, "
                f"sold in packs of {item.pack_size:g}"
            ),
        ))

    # 2. Create one order per supplier. Small orders are approved by the rule.
    try:
        for supplier_id, lines in lines_by_supplier.items():
            total = round(sum(line.quantity * line.unit_price for line in lines), 2)
            auto = can_auto_approve(total)
            order = PurchaseOrder(
                key=f"daily:{day}:{supplier_id}",
                supplier_id=supplier_id,
                needed_for=day,
                total=total,
                status="approved" if auto else "draft",
                decided_by="auto rule" if auto else None,
            )
            session.add(order)
            session.flush()  # gives the order its id
            for line in lines:
                line.order_id = order.id
                session.add(line)
            if auto:
                queue_order_email(session, order)
        session.commit()
    except IntegrityError:
        # Another request created the same orders first. Use those.
        session.rollback()
    return daily_orders(session, day)

def decide_order(session: Session, order_id: int, decision: str) -> bool:
    """Approve or reject a draft. Returns False if it was already decided."""
    result = session.exec(
        update(PurchaseOrder)
        .where(col(PurchaseOrder.id) == order_id, col(PurchaseOrder.status) == "draft")
        .values(status=decision, decided_by="manager")
    )
    changed = result.rowcount == 1
    if changed and decision == "approved":
        queue_order_email(session, session.get(PurchaseOrder, order_id))
    session.commit()
    return changed


def queue_order_email(session: Session, order: PurchaseOrder) -> None:
    """An approved order is emailed to the supplier. It waits as "queued" until
    the sync job sends it, so approving never waits on Gmail."""
    supplier = session.get(Supplier, order.supplier_id)
    items = session.exec(
        select(OrderLine, Ingredient)
        .where(OrderLine.ingredient_id == Ingredient.id, OrderLine.order_id == order.id)
    ).all()
    lines = "\n".join(f"  - {line.quantity:g} {item.unit} {item.name}" for line, item in items)
    session.add(SupplierMessage(
        supplier_id=supplier.id,
        direction="out",
        status="queued",
        order_id=order.id,
        subject=f"Order #{order.id} for delivery on {order.needed_for:%A %d %B}",
        body=(
            f"Hello {supplier.name},\n\nPlease deliver on {order.needed_for:%A %d %B}:\n{lines}\n\n"
            "Please reply to confirm, or tell us if anything is unavailable.\n\n"
            "Thank you,\nStockPilot (on behalf of the restaurant)"
        ),
    ))


@dataclass(frozen=True)
class ExpectedLine:
    """An order line, plus how much of it the supplier said it cannot deliver."""

    line: OrderLine
    item: Ingredient
    missing: float

    @property
    def arriving(self) -> float:
        return max(0.0, self.line.quantity - self.missing)


def expected_lines(session: Session, order: PurchaseOrder) -> list[ExpectedLine]:
    """What will really arrive. Used by the dashboard, the calendar and the invoice check."""
    missing = {
        i.ingredient_id: i.missing_quantity
        for i in session.exec(select(Incident).where(Incident.order_id == order.id))
    }
    rows = session.exec(
        select(OrderLine, Ingredient)
        .where(OrderLine.ingredient_id == Ingredient.id, OrderLine.order_id == order.id)
        .order_by(Ingredient.name)
    ).all()
    return [ExpectedLine(line, item, missing.get(item.id, 0.0)) for line, item in rows]


def expected_total(lines: list[ExpectedLine]) -> float:
    """The order total minus what will not arrive. The original total is kept as the record."""
    return round(sum(e.arriving * e.line.unit_price for e in lines), 2)

