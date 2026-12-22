"""Gmail and Google Calendar, through the official Google client.

Login happens once with `python -m app.google_login`, which saves token.json.
The server never opens a browser: without a valid token it simply reports
"Google not connected" and keeps working without email.

Scopes are the smallest that do the job: send email, read email (only the
threads StockPilot started are ever opened), and create calendar events.
"""
import base64
import re
from dataclasses import dataclass
from datetime import date, timedelta
from email.message import EmailMessage
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]
BACKEND = Path(__file__).resolve().parent.parent
CREDENTIALS_FILE = BACKEND / "credentials.json"  # from Google Cloud (never commit)
TOKEN_FILE = BACKEND / "token.json"  # created by the login (never commit)


class GoogleNotConnected(Exception):
    """There is no usable Google login yet."""


def is_connected() -> bool:
    return TOKEN_FILE.exists()


def login() -> None:
    """Opens the browser once so you can allow StockPilot to use Gmail and Calendar."""
    if not CREDENTIALS_FILE.exists():
        raise GoogleNotConnected(f"Put the OAuth client file at {CREDENTIALS_FILE}")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
    credentials = flow.run_local_server(port=0)
    TOKEN_FILE.write_text(credentials.to_json())


def load_credentials() -> Credentials:
    if not TOKEN_FILE.exists():
        raise GoogleNotConnected("Run: python -m app.google_login")
    credentials = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if credentials.valid:
        return credentials
    if not credentials.refresh_token:
        raise GoogleNotConnected("Google login is incomplete. Run: python -m app.google_login")
    try:
        credentials.refresh(Request())
    except RefreshError as error:
        # In Google's "Testing" mode a login lasts about 7 days.
        raise GoogleNotConnected("Google login expired. Run: python -m app.google_login") from error
    TOKEN_FILE.write_text(credentials.to_json())
    return credentials


# ---- Gmail ----------------------------------------------------------------------


@dataclass(frozen=True)
class MailItem:
    id: str
    subject: str
    body: str


class Gmail:
    def __init__(self, credentials: Credentials) -> None:
        self._api = build("gmail", "v1", credentials=credentials, cache_discovery=False)

    def send(self, to: str, subject: str, body: str, thread_id: str | None = None) -> tuple[str, str]:
        """Sends a plain-text email. Returns (Gmail message id, thread id)."""
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        payload: dict = {"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()}
        if thread_id:
            payload["threadId"] = thread_id
        sent = self._api.users().messages().send(userId="me", body=payload).execute()
        return sent["id"], sent["threadId"]

    def thread_messages(self, thread_id: str) -> list[MailItem]:
        """Every message in one thread, oldest first."""
        thread = self._api.users().threads().get(userId="me", id=thread_id, format="full").execute()
        return [
            MailItem(id=m["id"], subject=_header(m["payload"], "Subject"), body=_plain_text(m["payload"]))
            for m in thread.get("messages", [])
        ]


def _header(payload: dict, name: str) -> str:
    return next((h["value"] for h in payload.get("headers", []) if h["name"].lower() == name.lower()), "")


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _plain_text(payload: dict) -> str:
    """The text of an email: the plain-text part, or the HTML part with its tags removed."""
    mime = payload.get("mimeType", "")
    data = payload.get("body", {}).get("data")
    if mime == "text/plain" and data:
        return _decode(data)
    parts = payload.get("parts", [])
    for part in parts:
        if part.get("mimeType") == "text/plain" or part.get("parts"):
            text = _plain_text(part)
            if text:
                return text
    for part in parts:
        if part.get("mimeType") == "text/html" and part.get("body", {}).get("data"):
            return re.sub(r"<[^>]+>", " ", _decode(part["body"]["data"]))
    if mime == "text/html" and data:
        return re.sub(r"<[^>]+>", " ", _decode(data))
    return ""


_QUOTE_HEADER = re.compile(r"^\s*(On .*wrote:|-+\s*Original Message\s*-+|From:\s.*)\s*$", re.IGNORECASE)


def strip_quoted(text: str) -> str:
    """Keeps only the new part of a reply, dropping the quoted earlier emails.

    Without this, Gemini would also read our own order text quoted underneath.
    """
    lines = text.splitlines()
    kept = []
    for index, line in enumerate(lines):
        next_line = lines[index + 1].strip() if index + 1 < len(lines) else ""
        starts_quote = (
            line.lstrip().startswith(">")
            or _QUOTE_HEADER.match(line)
            or (line.startswith("On ") and next_line.endswith("wrote:"))  # Gmail wraps long headers
        )
        if starts_quote:
            break
        kept.append(line)
    return "\n".join(kept).strip()


# ---- Calendar ---------------------------------------------------------------------


class GoogleCalendar:
    def __init__(self, credentials: Credentials) -> None:
        self._api = build("calendar", "v3", credentials=credentials, cache_discovery=False)

    def put_all_day_event(self, event_id: str, day: date, title: str, description: str) -> None:
        """Creates the event with OUR id, or updates it if it already exists.

        Using our own id means repeating the call can never make a duplicate.
        """
        body = {
            "id": event_id,
            "summary": title,
            "description": description,
            "start": {"date": day.isoformat()},
            "end": {"date": (day + timedelta(days=1)).isoformat()},
        }
        try:
            self._api.events().insert(calendarId="primary", body=body).execute()
        except HttpError as error:
            if error.resp.status != 409:  # 409 = an event with this id already exists
                raise
            self._api.events().update(calendarId="primary", eventId=event_id, body=body).execute()
