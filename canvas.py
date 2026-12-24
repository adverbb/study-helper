"""Read upcoming assignments from a Canvas calendar (.ics) feed."""
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests
from icalendar import Calendar

MAX_BYTES = 5_000_000


def normalize(url):
    return re.sub(r"^webcal://", "https://", url.strip())


def check_url(url):
    """Match the whole link, so no trick character can point the request at another host."""
    m = re.fullmatch(r"https://([a-z0-9.-]+)/feeds/calendars/[\w.%~-]+(?:\?[\w.%~=&-]*)?", url, re.I | re.A)
    host = m[1].lower() if m else ""
    if not host or not (host.endswith(".instructure.com") or host == os.getenv("CANVAS_HOST")):
        raise ValueError("That is not a Canvas calendar feed link. "
                         "If your school uses its own domain, set CANVAS_HOST.")


def read_event(e):
    """One assignment, or None if the event is something else or unreadable."""
    if "assignment" not in str(e.get("uid", "")) or not e.get("dtstart"):
        return None
    try:
        due = e.decoded("dtstart")
        all_day = not isinstance(due, datetime)  # Canvas sends 11:59 PM deadlines this way
        if all_day:
            due = datetime(due.year, due.month, due.day, 23, 59).astimezone()
        elif due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError, AttributeError, KeyError):
        return None  # one bad event should not lose the calendar
    summary = str(e.get("summary", ""))
    m = re.match(r"(.*?)\s*\[(.*)\]\s*$", summary)
    title, course = m.groups() if m else (summary, "")
    text = re.sub(r"https?://\S+", " ", str(e.get("description", "")))
    return {"title": title, "course": course, "due": due, "all_day": all_day,
            "text": " ".join(text.split())[:1500]}


def parse(ics, now=None, days=30, past=1):
    now = now or datetime.now(timezone.utc)
    try:
        events = Calendar.from_ical(ics).walk("VEVENT")
    except (ValueError, IndexError, KeyError):
        raise ValueError("Canvas sent a calendar that could not be read. Copy the feed link again.") from None
    found = [a for a in map(read_event, events)
             if a and now - timedelta(days=past) <= a["due"] <= now + timedelta(days=days)]
    return sorted(found, key=lambda a: a["due"])


def upcoming_or_recent(ics):
    """(assignments, recent). Between terms, fall back to the last 60 days, newest first."""
    items = parse(ics)
    if items:
        return items, False
    items = parse(ics, days=0, past=60)[::-1]
    return items, bool(items)


def fetch(url):
    url = normalize(url)
    check_url(url)
    body, start = b"", time.monotonic()
    try:
        with requests.get(url, timeout=10, allow_redirects=False, stream=True) as r:
            if r.status_code != 200:
                raise ValueError(f"Canvas returned {r.status_code}. Copy the feed link again.")
            for chunk in r.iter_content(16384):
                body += chunk
                if len(body) > MAX_BYTES or time.monotonic() - start > 20:
                    raise ValueError("That calendar is too large or too slow to load.")
    except requests.RequestException:
        raise ValueError("Could not reach Canvas. Try again in a minute.") from None
    return upcoming_or_recent(body)
