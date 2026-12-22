"""Database tables.

Dish --< RecipeLine >-- Ingredient --< SupplierPrice >-- Supplier
DailySales: how many of each dish sold per day.
DayInfo:    what kind of day it was (temperature, holiday).
PurchaseOrder --< OrderLine: what we buy.
Incident --< Quote: a supplier cannot deliver, and other suppliers' offers.
SupplierMessage: every email to or from a supplier.
JobRun: what the background jobs did.
Invoice: a checked supplier invoice and what was wrong with it.
"""
from datetime import UTC, date, datetime

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


class Supplier(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    email: str


class Ingredient(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    unit: str
    stock: float
    safety_stock: float  # minimum we always want left over
    pack_size: float  # suppliers only sell whole packs


class SupplierPrice(SQLModel, table=True):
    """Which supplier sells which ingredient. Several can sell the same one,
    which is what lets the agent find an alternative later."""

    supplier_id: int = Field(foreign_key="supplier.id", primary_key=True)
    ingredient_id: int = Field(foreign_key="ingredient.id", primary_key=True)
    unit_price: float
    preferred: bool = False


class Dish(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    price: float


class RecipeLine(SQLModel, table=True):
    dish_id: int = Field(foreign_key="dish.id", primary_key=True)
    ingredient_id: int = Field(foreign_key="ingredient.id", primary_key=True)
    quantity: float  # amount used in ONE portion


class DailySales(SQLModel, table=True):
    day: date = Field(primary_key=True)
    dish_id: int = Field(foreign_key="dish.id", primary_key=True)
    quantity: int


class DayInfo(SQLModel, table=True):
    day: date = Field(primary_key=True)
    max_temp_c: float
    is_holiday: bool = False


class PurchaseOrder(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(unique=True)  # e.g. "daily:2026-12-22:1", blocks duplicates
    supplier_id: int = Field(foreign_key="supplier.id")
    needed_for: date
    total: float
    status: str = "draft"  # draft -> approved or rejected
    decided_by: str | None = None  # "manager" or "auto rule"
    # Chosen before the first Calendar call and reused, so a retry never makes a second event.
    calendar_event_id: str | None = None
    in_calendar: bool = False


class OrderLine(SQLModel, table=True):
    order_id: int = Field(foreign_key="purchaseorder.id", primary_key=True)
    ingredient_id: int = Field(foreign_key="ingredient.id", primary_key=True)
    quantity: float
    unit_price: float
    reason: str

def _now() -> datetime:
    return datetime.now(UTC)


class Incident(SQLModel, table=True):
    """A supplier cannot deliver (part of) something we ordered."""

    # One incident per order and ingredient: reading the same email twice changes nothing.
    __table_args__ = (UniqueConstraint("order_id", "ingredient_id"),)

    id: int | None = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="purchaseorder.id")
    ingredient_id: int = Field(foreign_key="ingredient.id")
    missing_quantity: float
    # collecting_quotes -> recommended | no_offer   (or no_alternative straight away)
    status: str = "collecting_quotes"
    impact: str  # plain-language summary for the manager
    revenue_at_risk: float
    replacement_order_id: int | None = Field(default=None, foreign_key="purchaseorder.id")
    created_at: datetime = Field(default_factory=_now)


class Quote(SQLModel, table=True):
    """Another supplier's answer to our request for a price."""

    incident_id: int = Field(foreign_key="incident.id", primary_key=True)
    supplier_id: int = Field(foreign_key="supplier.id", primary_key=True)
    # requested -> offered | declined | price_asked (said yes, no price: we ask once)
    # price_asked -> offered | declined | no_price
    status: str = "requested"
    unit_price: float | None = None


class SupplierMessage(SQLModel, table=True):
    """Every email to or from a supplier.

    Outgoing emails wait here as "queued" until the email sender (Part 5) sends them.
    """

    id: int | None = Field(default=None, primary_key=True)
    supplier_id: int = Field(foreign_key="supplier.id")
    direction: str  # "in" or "out"
    subject: str
    body: str
    # in: new -> handled | unmatched | failed | ignored
    # out: queued -> sending -> sent   (or skipped: demo address that cannot receive mail)
    status: str
    incident_id: int | None = Field(default=None, foreign_key="incident.id")  # about a supplier problem
    order_id: int | None = Field(default=None, foreign_key="purchaseorder.id")  # about an order
    gmail_id: str | None = Field(default=None, unique=True)  # each Gmail message is handled once
    thread_id: str | None = Field(default=None, index=True)  # replies arrive in the same thread
    created_at: datetime = Field(default_factory=_now)


class JobRun(SQLModel, table=True):
    """One run of a background job, shown on the dashboard as the agent's activity."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    started_at: datetime = Field(default_factory=_now)
    finished_at: datetime | None = None
    ok: bool = False
    summary: str = ""


class Invoice(SQLModel, table=True):
    """A supplier invoice, checked against the order and what could actually arrive."""

    id: int | None = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="purchaseorder.id", index=True)
    billed_total: float
    expected_total: float
    overcharge: float  # money we should not pay
    # [{"item": ..., "problem": ..., "extra_cost": ...}], kept as JSON
    findings: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    claim_sent: bool = False  # the manager sent the supplier a claim email
    created_at: datetime = Field(default_factory=_now)

