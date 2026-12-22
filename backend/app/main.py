"""The web API. Run:  uvicorn app.main:app --reload"""
import base64
import binascii
import os
from contextlib import asynccontextmanager
from datetime import date, timedelta

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from . import google_api
from .ai import AI, AIError, Gemini
from .db import create_tables, get_session
from .forecast import backtest
from .invoices import check_invoice, queue_claim
from .jobs import JOBS, JobBusy, run_job, start_scheduler
from .models import (
    Dish, Incident, Ingredient, Invoice, JobRun, PurchaseOrder, Quote, Supplier, SupplierMessage,
)
from .orders import create_daily_orders, decide_order, expected_lines, expected_total
from .planning import NoHistoryError, load_history, predict
from .recovery import choose_supplier, handle_supplier_email

load_dotenv()


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_tables()
    scheduler = start_scheduler()  # the proactive part: runs jobs without anyone clicking
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="StockPilot", lifespan=lifespan)


# ---- Errors: turn our own exceptions into clear HTTP answers ------------------


@app.exception_handler(NoHistoryError)
def no_history(_: Request, error: NoHistoryError):
    return JSONResponse(status_code=409, content={"detail": str(error)})


@app.exception_handler(AIError)
def ai_failed(_: Request, error: AIError):
    return JSONResponse(status_code=503, content={"detail": f"AI unavailable: {error}"})


def get_ai() -> AI:
    """FastAPI dependency. Tests replace it with a fake AI."""
    return Gemini.from_env()


# ---- Forecast -------------------------------------------------------------------


@app.get("/api/forecast")
def get_forecast(
    day: date | None = None,
    temp: float | None = None,
    holiday: bool = False,
    session: Session = Depends(get_session),
):
    """Forecast one day. Pass temp or holiday to ask "what if?"."""
    target = day or date.today() + timedelta(days=1)
    predicted, needed, temp, source = predict(session, target, temp, holiday)
    return {
        "day": target,
        "max_temp_c": round(temp, 1),
        "weather_source": source,
        "is_holiday": holiday,
        "dishes": [
            {"name": d.name, "expected_sales": round(predicted[d.id].quantity), "reason": predicted[d.id].reason}
            for d in session.exec(select(Dish)) if d.id in predicted
        ],
        "ingredients": [
            {
                "name": i.name, "unit": i.unit, "needed": round(needed.get(i.id, 0), 2), "in_stock": i.stock,
                "enough": i.stock - needed.get(i.id, 0) >= i.safety_stock,
            }
            for i in session.exec(select(Ingredient))
        ],
    }


@app.get("/api/forecast/accuracy")
def get_accuracy(session: Session = Depends(get_session)):
    sales, days = load_history(session)
    return backtest(sales, days)


# ---- Orders ---------------------------------------------------------------------


def describe_order(session: Session, order: PurchaseOrder) -> dict:
    # Includes what the supplier told us it cannot deliver, so the order shows the real picture.
    lines = expected_lines(session, order)
    emailed = session.exec(
        select(SupplierMessage.id).where(SupplierMessage.order_id == order.id, SupplierMessage.status == "sent")
    ).first()
    return {
        "id": order.id,
        "supplier": session.get(Supplier, order.supplier_id).name,
        "emailed": emailed is not None,
        "in_calendar": order.in_calendar,
        "needed_for": order.needed_for,
        "status": order.status,
        "decided_by": order.decided_by,
        "total": order.total,
        "expected_total": expected_total(lines),
        "invoice": latest_invoice(session, order.id),
        "lines": [
            {
                "ingredient": e.item.name, "quantity": e.line.quantity, "unit": e.item.unit,
                "unit_price": e.line.unit_price, "reason": e.line.reason, "missing": e.missing,
            }
            for e in lines
        ],
    }


@app.post("/api/orders/plan")
def plan_orders(session: Session = Depends(get_session)):
    """Create tomorrow's orders. Safe to call twice."""
    tomorrow = date.today() + timedelta(days=1)
    _, needed, _, _ = predict(session, tomorrow, temp=None, holiday=False)
    return [describe_order(session, o) for o in create_daily_orders(session, tomorrow, needed)]


@app.get("/api/orders")
def list_orders(session: Session = Depends(get_session)):
    return [describe_order(session, o) for o in session.exec(select(PurchaseOrder))]


def decide(session: Session, order_id: int, decision: str) -> dict:
    changed = decide_order(session, order_id, decision)
    order = session.get(PurchaseOrder, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    if not changed:
        raise HTTPException(409, f"Order is already {order.status}")
    return describe_order(session, order)


@app.post("/api/orders/{order_id}/approve")
def approve_order(order_id: int, session: Session = Depends(get_session)):
    return decide(session, order_id, "approved")


@app.post("/api/orders/{order_id}/reject")
def reject_order(order_id: int, session: Session = Depends(get_session)):
    return decide(session, order_id, "rejected")


# ---- Supplier emails and recovery ---------------------------------------------------


class InboundEmail(BaseModel):
    supplier_id: int
    subject: str = Field(default="", max_length=300)
    body: str = Field(min_length=1, max_length=5000)


def describe_incident(session: Session, incident: Incident) -> dict:
    ingredient = session.get(Ingredient, incident.ingredient_id)
    original = session.get(PurchaseOrder, incident.order_id)
    quotes = session.exec(
        select(Quote, Supplier).where(Quote.supplier_id == Supplier.id, Quote.incident_id == incident.id)
    ).all()
    replacement = incident.replacement_order_id and session.get(PurchaseOrder, incident.replacement_order_id)
    return {
        "id": incident.id,
        "status": incident.status,
        "ingredient": ingredient.name,
        "missing_quantity": incident.missing_quantity,
        "unit": ingredient.unit,
        "supplier": session.get(Supplier, original.supplier_id).name,
        "needed_for": original.needed_for,
        "impact": incident.impact,
        "revenue_at_risk": incident.revenue_at_risk,
        "quotes": [
            {"supplier": supplier.name, "status": quote.status, "unit_price": quote.unit_price}
            for quote, supplier in quotes
        ],
        "replacement_order": describe_order(session, replacement) if replacement else None,
    }


@app.get("/api/suppliers")
def list_suppliers(session: Session = Depends(get_session)):
    return session.exec(select(Supplier)).all()


@app.post("/api/emails/inbound")
def receive_email(email: InboundEmail, session: Session = Depends(get_session), ai: AI = Depends(get_ai)):
    """A supplier's email arrives. For now you paste it here; Part 5 connects Gmail."""
    try:
        result = handle_supplier_email(session, ai, email.supplier_id, email.subject, email.body)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    return {
        "message_status": result.message.status,
        "note": explain_result(result.message.status, len(result.incidents)),
        "incidents": [describe_incident(session, i) for i in result.incidents],
    }


def explain_result(status: str, incident_count: int) -> str:
    """One plain sentence for the dashboard, so nobody has to decode a status."""
    if status == "unmatched":
        return "This supplier has no sent order or open price request, so there was nothing to match it to."
    if incident_count == 0:
        return "Read it. Nothing needs action."
    return f"Updated {incident_count} supplier problem(s)."


@app.get("/api/emails")
def list_emails(session: Session = Depends(get_session)):
    """Every email in and out. Outgoing ones are "queued" until Part 5 sends them."""
    rows = session.exec(
        select(SupplierMessage, Supplier)
        .where(SupplierMessage.supplier_id == Supplier.id)
        .order_by(col(SupplierMessage.id).desc())
    ).all()
    return [{**message.model_dump(), "supplier": supplier.name} for message, supplier in rows]


@app.get("/api/incidents")
def list_incidents(session: Session = Depends(get_session)):
    incidents = session.exec(select(Incident).order_by(col(Incident.id).desc())).all()
    return [describe_incident(session, i) for i in incidents]


@app.post("/api/incidents/{incident_id}/decide")
def decide_incident(incident_id: int, session: Session = Depends(get_session)):
    """Choose now from the quotes received so far, without waiting for the rest."""
    incident = session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(404, "Incident not found")
    return describe_incident(session, choose_supplier(session, incident))


# ---- Agent status and background jobs -----------------------------------------------


@app.get("/api/status")
def get_status(session: Session = Depends(get_session)):
    """What is connected, and what each background job did last."""
    last_runs = {}
    for name in JOBS:
        run = session.exec(select(JobRun).where(JobRun.name == name).order_by(col(JobRun.id).desc())).first()
        last_runs[name] = run.model_dump() if run else None
    return {
        "google_connected": google_api.is_connected(),
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
        "scheduler_on": os.getenv("SCHEDULER", "on") != "off",
        "jobs": last_runs,
    }


@app.post("/api/jobs/{name}/run")
def run_job_now(name: str):
    """Runs a background job immediately (handy for demos)."""
    if name not in JOBS:
        raise HTTPException(404, f"Unknown job {name!r}")
    try:
        return run_job(name)
    except JobBusy as error:
        raise HTTPException(409, str(error)) from error


# ---- Invoice check ----------------------------------------------------------------------

INVOICE_FILE_TYPES = {"image/png", "image/jpeg", "image/webp", "application/pdf"}
MAX_INVOICE_BYTES = 5 * 1024 * 1024


class InvoiceUpload(BaseModel):
    """Paste the invoice text, or send a photo/PDF as base64 (or both)."""

    text: str = Field(default="", max_length=20_000)
    file_base64: str | None = Field(default=None, max_length=8_000_000)
    mime_type: str | None = None


def latest_invoice(session: Session, order_id: int) -> dict | None:
    invoice = session.exec(
        select(Invoice).where(Invoice.order_id == order_id).order_by(col(Invoice.id).desc())
    ).first()
    return invoice.model_dump() if invoice else None


@app.post("/api/orders/{order_id}/invoice")
def upload_invoice(
    order_id: int, upload: InvoiceUpload, session: Session = Depends(get_session), ai: AI = Depends(get_ai)
):
    order = session.get(PurchaseOrder, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    if order.status != "approved":
        raise HTTPException(409, "Only approved orders have invoices")

    attachment = None
    if upload.file_base64:
        if upload.mime_type not in INVOICE_FILE_TYPES:
            raise HTTPException(422, "Upload a PNG, JPEG, WebP or PDF file")
        try:
            data = base64.b64decode(upload.file_base64, validate=True)
        except binascii.Error as error:
            raise HTTPException(422, "The file could not be read") from error
        if len(data) > MAX_INVOICE_BYTES:
            raise HTTPException(422, "The file is larger than 5 MB")
        attachment = (data, upload.mime_type)
    if not upload.text.strip() and attachment is None:
        raise HTTPException(422, "Paste the invoice text or attach a photo or PDF")

    invoice = check_invoice(session, ai, order, upload.text, attachment)
    return invoice.model_dump()


@app.post("/api/invoices/{invoice_id}/claim")
def send_claim(invoice_id: int, session: Session = Depends(get_session)):
    """The manager decides to ask the supplier for a correction. Sent by the next sync."""
    invoice = session.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    if not queue_claim(session, invoice):
        raise HTTPException(409, "No claim to send: nothing was overcharged, or it was already sent")
    return invoice.model_dump()

