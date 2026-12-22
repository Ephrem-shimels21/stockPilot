"""The agent's background jobs, and the scheduler that runs them on its own.

  plan  every morning (PLAN_TIME, default 07:00): forecast and create tomorrow's orders
  sync  every minute: emails out, replies in, calendar, expired price requests

Both can also be started from the dashboard ("Run now"). A lock stops the same
job from running twice at once, and every run is saved as a JobRun.
"""
import logging
import os
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlmodel import Session

from .ai import AIError, Gemini
from .db import engine
from .google_api import GoogleCalendar, Gmail, GoogleNotConnected, load_credentials
from .models import JobRun
from .orders import create_daily_orders
from .planning import predict
from .sync import add_deliveries, close_expired_quotes, read_replies, send_queued

log = logging.getLogger(__name__)


class JobBusy(Exception):
    """The job is already running."""


def plan_tomorrow(session: Session) -> str:
    tomorrow = date.today() + timedelta(days=1)
    _, needed, _, _ = predict(session, tomorrow)
    orders = create_daily_orders(session, tomorrow, needed)
    waiting = sum(o.status == "draft" for o in orders)
    return f"{len(orders)} order(s) for {tomorrow:%A}; {waiting} waiting for approval"


def _sentence(parts: list[str]) -> str:
    text = "; ".join(parts)
    return text[:1].upper() + text[1:]


def sync_everything(session: Session) -> str:
    parts = []
    if closed := close_expired_quotes(session):
        parts.append(f"decided {closed} problem(s) that waited too long")
    try:
        credentials = load_credentials()
    except GoogleNotConnected as error:
        return _sentence([*parts, f"Google not connected ({error})"])

    mailbox = Gmail(credentials)
    parts.append(f"sent {send_queued(session, mailbox)} email(s)")
    try:
        parts.append(f"read {read_replies(session, mailbox, Gemini.from_env())} reply(ies)")
    except AIError as error:
        parts.append(f"replies not read ({error})")
    parts.append(f"added {add_deliveries(session, GoogleCalendar(credentials))} calendar event(s)")
    return _sentence(parts)


JOBS: dict[str, Callable[[Session], str]] = {"plan": plan_tomorrow, "sync": sync_everything}
_locks = {name: threading.Lock() for name in JOBS}


def run_job(name: str) -> JobRun:
    if not _locks[name].acquire(blocking=False):
        raise JobBusy(f"{name} is already running")
    try:
        with Session(engine) as session:
            run = JobRun(name=name)
            try:
                run.summary = JOBS[name](session)
                run.ok = True
            except Exception as error:  # a job must never crash the scheduler
                log.exception("Job %s failed", name)
                session.rollback()
                run.summary = f"Failed: {error}"[:300]
            run.finished_at = datetime.now(UTC)
            session.add(run)
            session.commit()
            session.refresh(run)
            return run
    finally:
        _locks[name].release()


def _scheduled(name: str) -> None:
    try:
        run_job(name)
    except JobBusy:
        pass  # the previous run (or a "Run now") is still going


def start_scheduler() -> BackgroundScheduler | None:
    if os.getenv("SCHEDULER", "on") == "off":
        return None
    hour, minute = (int(x) for x in os.getenv("PLAN_TIME", "07:00").split(":"))
    scheduler = BackgroundScheduler()
    scheduler.add_job(_scheduled, "interval", minutes=1, args=["sync"], id="sync", coalesce=True)
    scheduler.add_job(_scheduled, "cron", hour=hour, minute=minute, args=["plan"], id="plan", coalesce=True)
    scheduler.start()
    return scheduler
