"""The owner's own calendar and reminders, and how they write, so it can act for them and sound like them.

Calendar and Reminders are asked through macOS, which shows its own permission question first. Nothing is copied or kept.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path

from prontus.hindi import is_hindi

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_HINDI_DAYS = {"somvar": 0, "mangalvar": 1, "budhvar": 2, "guruvar": 3, "shukravar": 4, "shanivar": 5, "ravivar": 6, "itvar": 6}
_TODAY = re.compile(r"(?:what(?:'s| is| do i have)? (?:on )?(?:my )?(?:calendar|schedule|agenda|plan|plans|meetings?|day)(?: like)?|(?:do i have )?any meetings|"
                    r"brief me|my day|daily brief|morning brief|what(?:'s| is) next|next meeting|what do i have|"
                    r"(?:aaj|kal) (?:ka |ki |mera |meri |mere )*(?:kya )?(?:plan|schedule|meetings?|kaam|program)(?: kya)?(?: hai| hain)?|"
                    r"(?:aaj|kal) (?:kitni |kaunsi |koi )?meetings?(?: hai| hain)?)(?: (?:for )?(?P<day>today|tomorrow))?(?: brief)?", re.I)
_REMIND = re.compile(r"(?:remind me|set a reminder|add a reminder|reminder) (?:to |for |about )?(.+)|(?:mujhe )?yaad dila(?:na|o|do|dena| do| dena) (?:ki |ke )?(.+)", re.I)


@dataclass
class Me:
    name: str = ""
    about: str = ""      # work, languages, anything that helps
    style: str = ""      # how they write, or a message or two they wrote
    sign: str = ""       # how they end an email
    wants: str = ""      # how they like things done: "use Apple Mail for email"

    @classmethod
    def load(cls, path: Path) -> Me:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(**{f.name: str(data.get(f.name, ""))[:2000] for f in fields(cls)})
        except (OSError, ValueError, AttributeError):
            return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=1)

    def lines(self) -> list[str]:
        """For the model, so that it writes as the owner would."""
        out = []
        if self.name or self.about:
            out.append(f"The owner is {self.name or 'not named'}. {self.about}".strip())
        if self.style:
            out.append(f"When you write for the owner, write as them, in the first person and in this style: {self.style[:900]}")
        if self.wants:
            out.append(f"How the owner likes things done. Follow it unless this request says otherwise: {self.wants[:900]}")
        if self.sign:
            out.append(f"They end emails with: {self.sign[:120]}")
        return out


def when(text: str, now: datetime | None = None) -> tuple[datetime | None, str]:
    """Finds a time in plain words and returns it with the rest of the sentence. None if there is no time in it."""
    now = now or datetime.now()
    day, clock, rest = None, None, f" {text.strip()} "

    def take(pattern: str) -> re.Match | None:
        nonlocal rest
        m = re.search(pattern, rest, re.I)
        if m:
            rest = f"{rest[:m.start()]} {rest[m.end():]}"
        return m

    if m := take(r"\s(?:in|after) (\d{1,3}|an?|half an) (minute|min|hour|day|week)s?\s|\s(\d{1,3}) (minute|min|ghante|din) (?:mein|baad|me)\s"):
        count = 0.5 if (m[1] or "").startswith("half") else 1 if m[1] in {"a", "an"} else int(m[1] or m[3])
        unit = (m[2] or m[4]).lower()
        minutes = {"minute": 1, "min": 1, "hour": 60, "ghante": 60, "day": 1440, "din": 1440, "week": 10080}[unit]
        return now + timedelta(minutes=count * minutes), _tidy(rest)
    if take(r"\s(?:on |by )?(?:day after tomorrow|parso)\s"):
        day = now.date() + timedelta(days=2)
    elif take(r"\s(?:by )?(?:tomorrow|kal)\s"):
        day = now.date() + timedelta(days=1)
    elif take(r"\s(?:by )?(?:today|aaj)\s"):
        day = now.date()
    elif m := take(rf"\s(?:on |by |next |this )*({'|'.join([*_DAYS, *_HINDI_DAYS])})(?: ko)?\s"):
        number = _DAYS.index(m[1].lower()) if m[1].lower() in _DAYS else _HINDI_DAYS[m[1].lower()]
        day = now.date() + timedelta(days=(number - now.weekday() - 1) % 7 + 1)
    part = take(r"\s(?:in the |this |at )?(morning|subah|savere|noon|dopahar|afternoon|evening|shaam|sham|tonight|night|raat)(?: ko| mein| me)?\s")
    m = take(r"\s(?:at |by |around |@ ?)?(\d{1,2})[:.](\d\d) ?(am|pm)?(?: baje)?\s|\s(?:at |by |around |@ ?)(\d{1,2}) ?(am|pm|o'?clock)?\s|"
             r"\s(\d{1,2}) ?(am|pm|baje|o'?clock)\s")
    if m:
        hour, minute = int(m[1] or m[4] or m[6]), int(m[2] or 0)
        half = (m[3] or m[5] or m[7] or "").lower()
        word = (part[1] if part else "").lower()
        if hour > 23 or minute > 59:
            return None, text
        if half == "pm" or word in {"dopahar", "afternoon", "evening", "shaam", "sham", "tonight", "night", "raat", "noon"}:
            hour = hour % 12 + 12 if hour <= 12 else hour
        elif half == "am" or word in {"morning", "subah", "savere"}:
            hour %= 12
        elif 1 <= hour <= 7:  # "at 5" is hardly ever five in the morning
            hour += 12
        clock = (hour, minute)
    elif part:
        clock = {"m": (9, 0), "s": (9, 0), "n": (12, 0), "d": (14, 0), "a": (15, 0), "e": (18, 0), "t": (20, 0), "r": (21, 0)}[part[1][0].lower()]
        clock = (18, 0) if part[1].lower() in {"shaam", "sham"} else (21, 0) if part[1].lower() == "night" else clock
    if day is None and clock is None:
        return None, text
    found = datetime.combine(day or now.date(), datetime.min.time()).replace(hour=(clock or (9, 0))[0], minute=(clock or (9, 0))[1])
    if day is None and found <= now:
        found += timedelta(days=1)
    return found, _tidy(rest)


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" ,.").removeprefix("to ").removeprefix("ki ").strip()


def spoken(moment: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now()
    clock = moment.strftime("%I:%M %p").lstrip("0").replace(":00", "")
    days = (moment.date() - now.date()).days
    return f"{ {0: 'today', 1: 'tomorrow'}.get(days) or moment.strftime('%A') if days < 7 else moment.strftime('%d %B')} at {clock}"


def reminder(request: str) -> tuple[str, datetime | None] | None:
    m = _REMIND.fullmatch(request.strip(" .!?।"))
    if not m:
        return None
    moment, what = when(m[1] or m[2])
    return (what, moment) if what else None


_EVENT = re.compile(r"(?:please )?(?:schedule|book|set up|put|add|create|plan) (?:an? |the )?(.+)", re.I)
_MEETS = re.compile(r"\b(?:meeting|lunch|dinner|breakfast|coffee|call|catch ?up|interview|appointment|event|party|gym|doctor|dentist|standup|sync|review)\b", re.I)


def event(request: str) -> tuple[str, datetime] | None:
    """'schedule lunch with Priya on Friday at 1pm'. Only with a day or time, and only for things that go in a calendar."""
    m = _EVENT.fullmatch(request.strip(" .!?।"))
    if not m or not _MEETS.search(m[1]) or re.search(r"\b(?:and then|, then|email|mail|tell|invite)\b", m[1], re.I):
        return None
    moment, what = when(re.sub(r"\s(?:in|on|to|into) (?:my |the )?calendar\b", "", m[1], flags=re.I))
    return (what[:1].upper() + what[1:], moment) if moment and what else None


def asks_day(request: str) -> int | None:
    """0 for today, 1 for tomorrow, None if this is not about the calendar."""
    m = _TODAY.fullmatch(request.strip(" .!?।"))
    return None if not m else int(bool((m["day"] or "").lower() == "tomorrow" or re.match(r"kal\b", request.strip(), re.I)))


class Diary:
    """Calendar and Reminders through EventKit. `ready` is False if macOS or the owner says no."""

    def __init__(self):
        self._store, self._allowed = None, {}

    def _open(self, kind: int) -> bool:
        if kind not in self._allowed:
            try:
                self._allowed[kind] = self._ask(kind)
            except Exception as e:  # without the calendar everything else still works
                print(f"Calendar: {type(e).__name__}: {e}")
                return False
        return self._allowed[kind]

    def _ask(self, kind: int) -> bool:
        try:
            import EventKit
        except ImportError:
            return False
        self._store = self._store or EventKit.EKEventStore.alloc().init()
        done, box = threading.Event(), []

        def answer(granted, error) -> None:
            box.append(bool(granted))
            done.set()

        ask = "requestFullAccessToEventsWithCompletion_" if kind == 0 else "requestFullAccessToRemindersWithCompletion_"
        if hasattr(self._store, ask):
            getattr(self._store, ask)(answer)
        else:
            self._store.requestAccessToEntityType_completion_(kind, answer)
        done.wait(60)
        return bool(box and box[0])

    def events(self, days: int) -> list[tuple[datetime, datetime, str, bool]] | None:
        if not self._open(0):
            return None
        from Foundation import NSDate

        start = datetime.combine(datetime.now().date() + timedelta(days=days), datetime.min.time())
        span = [NSDate.dateWithTimeIntervalSince1970_(t.timestamp()) for t in (start, start + timedelta(days=1))]
        found = self._store.eventsMatchingPredicate_(self._store.predicateForEventsWithStartDate_endDate_calendars_(*span, None)) or []
        return sorted((datetime.fromtimestamp(e.startDate().timeIntervalSince1970()), datetime.fromtimestamp(e.endDate().timeIntervalSince1970()),
                       str(e.title() or "Busy"), bool(e.isAllDay())) for e in found)

    def remind(self, what: str, moment: datetime | None) -> bool:
        if not self._open(1):
            return False
        import EventKit
        from Foundation import NSCalendar, NSDate

        item = EventKit.EKReminder.reminderWithEventStore_(self._store)
        item.setTitle_(what)
        item.setCalendar_(self._store.defaultCalendarForNewReminders())
        if moment:
            date = NSDate.dateWithTimeIntervalSince1970_(moment.timestamp())
            item.addAlarm_(EventKit.EKAlarm.alarmWithAbsoluteDate_(date))
            units = 4 | 8 | 16 | 32 | 64  # year, month, day, hour, minute
            item.setDueDateComponents_(NSCalendar.currentCalendar().components_fromDate_(units, date))
        good, _ = self._store.saveReminder_commit_error_(item, True, None)
        self._last = item if good else None
        return bool(good)

    def undo(self) -> bool:
        """Take back the reminder that was just made."""
        item, self._last = getattr(self, "_last", None), None
        return item is not None and bool(self._store.removeReminder_commit_error_(item, True, None)[0])

    def add_event(self, what: str, start: datetime, minutes: int) -> bool:
        if not self._open(0):
            return False
        import EventKit
        from Foundation import NSDate

        event = EventKit.EKEvent.eventWithEventStore_(self._store)
        event.setTitle_(what)
        event.setStartDate_(NSDate.dateWithTimeIntervalSince1970_(start.timestamp()))
        event.setEndDate_(NSDate.dateWithTimeIntervalSince1970_(start.timestamp() + minutes * 60))
        event.setCalendar_(self._store.defaultCalendarForNewEvents())
        good, _ = self._store.saveEvent_span_commit_error_(event, 0, True, None)
        return bool(good)


def day_text(events: list[tuple[datetime, datetime, str, bool]], days: int, hindi: bool) -> str:
    name = ("Aaj" if hindi else "Today") if days == 0 else ("Kal" if hindi else "Tomorrow")
    if not events:
        return f"{name} calendar mein kuch nahi hai." if hindi else f"{name} your calendar is clear."
    now = datetime.now()
    lines = [f"{name}:"]
    for start, end, title, whole in events[:14]:
        clock = ("poora din" if hindi else "all day") if whole else start.strftime("%I:%M %p").lstrip("0")
        lines.append(f"• {clock}  {title}{' (now)' if not whole and start <= now < end else ''}")
    return "\n".join(lines)


def answer(request: str, diary: Diary | None, check: Callable[[str, datetime | None], None] = lambda what, moment: None) -> str | None:
    """Calendar questions and reminders, or None if it is something else or macOS did not allow it."""
    if diary is None:
        return None
    hindi = is_hindi(request)
    if (days := asks_day(request)) is not None:
        events = diary.events(days)
        return None if events is None else day_text(events, days, hindi)
    if wanted := reminder(request):
        check(*wanted)  # the gate: it raises where the reminder may not be written
    if wanted and diary.remind(*wanted):
        what, moment = wanted
        at = f" {spoken(moment)}" if moment else ""
        return f"Theek hai, yaad dila dunga: {what}{at}." if hindi else f"I will remind you{at}: {what}."
    return None


def parse_moment(text: str) -> datetime | None:
    """A time written by a model: 2026-12-25 13:00."""
    try:
        moment = datetime.fromisoformat(text.strip().replace("T", " "))
    except ValueError:
        return None
    return moment.replace(tzinfo=None) if moment.timestamp() > time.time() - 60 else None
