"""Stand-ins for Gemini, Gmail and Google Calendar, so tests are fast, free and offline."""
from app.google_api import MailItem


class FakeAI:
    """Returns prepared answers in order and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []
        self.attachments = []

    def extract(self, instructions, text, schema, attachment=None):
        self.prompts.append(text)
        self.attachments.append(attachment)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeMailbox:
    """A tiny Gmail: sending starts (or continues) a thread, and you can reply in a thread."""

    def __init__(self):
        self.sent = []  # (to, subject, body, thread_id)
        self.threads: dict[str, list[MailItem]] = {}
        self._count = 0

    def _next_id(self):
        self._count += 1
        return f"m{self._count}"

    def send(self, to, subject, body, thread_id=None):
        message_id = self._next_id()
        thread_id = thread_id or f"t{self._count}"
        self.sent.append((to, subject, body, thread_id))
        self.threads.setdefault(thread_id, []).append(MailItem(message_id, subject, body))
        return message_id, thread_id

    def reply(self, thread_id, text):
        """A supplier replies; Gmail quotes the earlier email underneath, as real replies do."""
        quoted = "\n\nOn Tue, 22 Dec 2026 at 13:13, StockPilot <chef@example.com> wrote:\n> Please deliver:\n>   - 10 kg Chicken"
        self.threads[thread_id].append(MailItem(self._next_id(), "Re: order", text + quoted))

    def thread_messages(self, thread_id):
        return list(self.threads.get(thread_id, []))


class FakeCalendar:
    def __init__(self, fail_times=0):
        self.events = {}
        self.fail_times = fail_times

    def put_all_day_event(self, event_id, day, title, description):
        if self.fail_times:
            self.fail_times -= 1
            raise ConnectionError("calendar unavailable")
        self.events[event_id] = (day, title, description)
