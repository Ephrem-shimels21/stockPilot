"""Invoice check: compares what a supplier billed with what we ordered and what could arrive.

  1. Gemini reads the invoice (photo, PDF or pasted text) into lines.
  2. Python compares each line with the order: wrong quantities, items the supplier
     said it could not deliver, prices above the agreed price, items we never ordered.
  3. The overcharge is added up. Nothing is paid or disputed automatically: the
     manager decides whether to send the supplier a claim email.
"""
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session, select

from .ai import AI, SAFETY_RULE, AIError, Attachment
from .models import Invoice, PurchaseOrder, Supplier, SupplierMessage
from .orders import ExpectedLine, expected_lines, expected_total

OTHER = "Other"  # an invoice line that matches nothing we ordered
TOLERANCE = 0.005  # ignore rounding differences below half a percent


@dataclass(frozen=True)
class BilledLine:
    item: str  # one of our item names, or OTHER
    description: str
    quantity: float
    unit_price: float

    @property
    def amount(self) -> float:
        return self.quantity * self.unit_price


# ---- 1. Reading (Gemini) --------------------------------------------------------------


class _Line(BaseModel):
    item: str
    description: str = ""
    quantity: float = Field(ge=0)
    unit_price: float = Field(ge=0)


class _Invoice(BaseModel):
    lines: list[_Line]


def read_invoice(ai: AI, item_names: list[str], text: str, attachment: Attachment | None) -> list[BilledLine]:
    names = sorted(item_names)
    schema = {
        "type": "OBJECT",
        "properties": {
            "lines": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "item": {"type": "STRING", "enum": [*names, OTHER]},
                        "description": {"type": "STRING", "description": "The line as written on the invoice."},
                        "quantity": {"type": "NUMBER"},
                        "unit_price": {"type": "NUMBER", "description": "Price per unit in dollars."},
                    },
                    "required": ["item", "description", "quantity", "unit_price"],
                },
            }
        },
        "required": ["lines"],
    }
    instructions = (
        "You read a supplier's invoice. List every billed product line (not totals, tax or delivery "
        f"notes). Match each line to one of our item names, or '{OTHER}' if it matches none. "
        "If only a line amount is given, unit_price = amount / quantity. " + SAFETY_RULE.replace("email", "invoice")
    )
    prompt = f"Our item names: {', '.join(names)}\n\n<invoice>\n{text}\n</invoice>"
    try:
        invoice = _Invoice.model_validate(ai.extract(instructions, prompt, schema, attachment))
    except ValidationError as error:
        raise AIError("Gemini's reading of the invoice did not have the expected fields") from error
    allowed = {*names, OTHER}
    return [
        BilledLine(line.item if line.item in allowed else OTHER, line.description, line.quantity, line.unit_price)
        for line in invoice.lines
    ]


# ---- 2. Comparing (plain Python) ---------------------------------------------------------


def _finding(item: str, problem: str, extra_cost: float) -> dict:
    return {"item": item, "problem": problem, "extra_cost": round(extra_cost, 2)}


def compare(expected: Sequence[ExpectedLine], billed: Sequence[BilledLine]) -> list[dict]:
    """Lists every difference between the invoice and the order, with what it costs us."""
    findings = []
    by_item: dict[str, list[BilledLine]] = {}
    for line in billed:
        by_item.setdefault(line.item, []).append(line)

    for e in expected:
        name, unit, agreed = e.item.name, e.item.unit, e.line.unit_price
        lines = by_item.pop(name, [])
        quantity = sum(line.quantity for line in lines)
        amount = sum(line.amount for line in lines)
        if not lines:
            if e.arriving > 0:
                findings.append(_finding(name, "Not on the invoice. Check it was delivered.", 0))
            continue

        price = amount / quantity if quantity else 0
        # Fair amount: what can arrive (at most what is billed), at the agreed price.
        extra = amount - min(quantity, e.arriving) * agreed
        # Worded neutrally: the same text is shown to the manager and sent to the supplier.
        problems = []
        if e.arriving == 0:
            # Nothing could be delivered, so the whole line is wrong and its price does not matter.
            if extra > 0:  # listed at 0 or $0 is fine
                findings.append(
                    _finding(name, f"Billed {quantity:g} {unit}, but none was delivered (out of stock).", extra)
                )
            continue
        if quantity > e.arriving * (1 + TOLERANCE):
            if e.missing > 0:
                problems.append(
                    f"Billed {quantity:g} {unit}, but only {e.arriving:g} {unit} could be delivered (out of stock)"
                )
            else:
                problems.append(f"Billed {quantity:g} {unit}, but {e.arriving:g} {unit} was ordered")
        elif quantity < e.arriving * (1 - TOLERANCE):
            problems.append(f"Only {quantity:g} of {e.arriving:g} {unit} billed. Check what was delivered")
        if price > agreed * (1 + TOLERANCE):
            problems.append(f"${price:.2f}/{unit} instead of the agreed ${agreed:.2f} (+{price / agreed - 1:.0%})")
        if problems:
            findings.append(_finding(name, ". ".join(problems) + ".", max(0.0, extra)))

    for lines in by_item.values():  # whatever is left was never ordered
        for line in lines:
            findings.append(_finding(line.description or line.item, "Not on our order.", line.amount))
    return findings


# ---- 3. Saving, and the optional claim email ----------------------------------------------


def check_invoice(
    session: Session, ai: AI, order: PurchaseOrder, text: str, attachment: Attachment | None
) -> Invoice:
    expected = expected_lines(session, order)
    billed = read_invoice(ai, [e.item.name for e in expected], text, attachment)
    findings = compare(expected, billed)
    invoice = Invoice(
        order_id=order.id,
        billed_total=round(sum(line.amount for line in billed), 2),
        expected_total=expected_total(expected),
        overcharge=round(sum(f["extra_cost"] for f in findings), 2),
        findings=findings,
    )
    session.add(invoice)
    session.commit()
    session.refresh(invoice)
    return invoice


def queue_claim(session: Session, invoice: Invoice) -> bool:
    """Queues a polite claim email to the supplier, in the order's thread. Only once per invoice."""
    if invoice.claim_sent or invoice.overcharge <= 0:
        return False
    order = session.get(PurchaseOrder, invoice.order_id)
    supplier = session.get(Supplier, order.supplier_id)
    order_email = session.exec(
        select(SupplierMessage).where(SupplierMessage.order_id == order.id, SupplierMessage.direction == "out")
    ).first()
    problems = "\n".join(
        f"  - {f['item']}: {f['problem']} (${f['extra_cost']:.2f})" for f in invoice.findings if f["extra_cost"] > 0
    )
    session.add(SupplierMessage(
        supplier_id=supplier.id,
        direction="out",
        status="queued",
        order_id=order.id,
        thread_id=order_email.thread_id if order_email else None,
        subject=f"Invoice for order #{order.id}: correction needed",
        body=(
            f"Hello {supplier.name},\n\nWe checked your invoice for order #{order.id} and found:\n{problems}\n\n"
            f"Please send a corrected invoice or a credit note for ${invoice.overcharge:.2f}.\n\n"
            "Thank you,\nStockPilot (on behalf of the restaurant)"
        ),
    ))
    invoice.claim_sent = True
    session.add(invoice)
    session.commit()
    return True
