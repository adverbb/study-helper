"""Read upcoming assignments from a Canvas calendar (.ics) feed."""
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests
from icalendar import Calendar


def normalize(url):
    return re.sub(r"^webcal://", "https://", url.strip())


def check_url(url):
    p = urlparse(url)
    host = p.hostname or ""
    allowed = host.endswith(".instructure.com") or (host and host == os.getenv("CANVAS_HOST"))
    if p.scheme != "https" or not allowed or "/feeds/calendars/" not in p.path:
        raise ValueError("That is not a Canvas calendar feed link. "
                         "If your school uses its own domain, set CANVAS_HOST.")


def parse(ics, now=None, days=30, past=1):
    now = now or datetime.now(timezone.utc)
    found = []
    for e in Calendar.from_ical(ics).walk("VEVENT"):
        if "assignment" not in str(e.get("uid", "")) or not e.get("dtstart"):
            continue
        due = e.decoded("dtstart")
        all_day = not isinstance(due, datetime)  # Canvas sends 11:59 PM deadlines this way
        if all_day:
            due = datetime(due.year, due.month, due.day, 23, 59).astimezone()
        if not now - timedelta(days=past) <= due <= now + timedelta(days=days):
            continue
        summary = str(e.get("summary", ""))
        m = re.match(r"(.*?)\s*\[(.*)\]\s*$", summary)
        title, course = m.groups() if m else (summary, "")
        text = re.sub(r"https?://\S+", " ", str(e.get("description", "")))
        found.append({"title": title, "course": course, "due": due, "all_day": all_day,
                      "text": " ".join(text.split())[:1500]})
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
    r = requests.get(url, timeout=15, allow_redirects=False)
    if r.status_code != 200:
        raise ValueError(f"Canvas returned {r.status_code}. Copy the feed link again.")
    return upcoming_or_recent(r.content)
