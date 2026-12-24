"""Models and YouTube are faked, so tests need no network or keys."""
import html
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
os.environ["SQLITE_PATH"] = "/tmp/study-test.db"
os.environ.pop("DATABASE_URL", None)
if os.getenv("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import app as web  # noqa: E402
import canvas, db, metrics, rank, youtube  # noqa: E402,E401


def fake_embed(texts):
    out = np.zeros((len(texts), db.DIM))
    for row, text in zip(out, texts):
        for word in rank._words(text):
            row[sum(map(ord, word)) % db.DIM] += 1
        row /= np.linalg.norm(row) or 1
    return out


VIDEO = {"id": "abc", "title": "Linked lists", "channel": "c",
         "description": "0:00 Intro\n2:15 - Inserting a node\n10:02 Deleting a node"}


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(rank, "embed", fake_embed)
    monkeypatch.setattr(rank, "_cross_encoder", lambda path: lambda q, t: list(fake_embed(t) @ fake_embed([q])[0]))
    monkeypatch.setattr(youtube, "search", lambda q: [VIDEO])
    monkeypatch.setenv("YOUTUBE_API_KEY", "x")
    monkeypatch.setenv("LABELING", "1")
    web.recent.clear()
    for table in ("searches", "moments", "labels"):
        db.run(f"DELETE FROM {table}")


def test_feed():
    due = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y%m%dT%H%M%SZ")
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:event-assignment-1\r\n"
           f"DTSTART:{due}\r\nSUMMARY:Lab [CS 1]\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    assert canvas.parse(ics.encode())[0]["course"] == "CS 1"
    with pytest.raises(ValueError):
        canvas.check_url("https://evil.com/feeds/calendars/a.ics")


@pytest.mark.parametrize("method", rank.METHODS)
def test_methods_find_the_chapter(method):
    found = rank.moments([VIDEO])
    assert rank.top("deleting a node", found, method)[0]["start"] == 602


def test_search_label_evaluate():
    client = web.app.test_client()
    page = client.post("/videos", data={"title": "Lab", "text": "deleting a node"}).data.decode()
    assert "start=602" in page
    form = {k: html.unescape(re.search(f'name="{k}" value="([^"]*)"', page).group(1))
            for k in ("query", "candidates")}
    assert b"Tick every" in client.post("/label", data=form).data
    assert client.post("/label/save", data={**form, "relevant": "abc:602"}).status_code == 200
    assert metrics.evaluate(db.labels(), "bm25") == (1.0, 1.0, 1)
    assert client.get("/health").json == {"ok": True}
    assert client.get("/stats").json["search_p50_ms"] is not None


def test_quota_falls_back_to_stored_moments(monkeypatch):
    found = rank.moments([VIDEO])
    db.put_moments(found, fake_embed([m["text"] for m in found]))

    def out_of_quota(q):
        raise youtube.QuotaError("quota")

    monkeypatch.setattr(youtube, "search", out_of_quota)
    r = web.app.test_client().post("/videos", data={"title": "deleting a node"})
    assert b"start=602" in r.data


def test_bm25_server_never_loads_a_model(monkeypatch):
    monkeypatch.setenv("RANKER", "bm25")
    monkeypatch.setattr(rank, "embed", lambda t: pytest.fail("model loaded"))
    client = web.app.test_client()
    client.post("/videos", data={"title": "Lab", "text": "deleting a node"})

    def out_of_quota(q):
        raise youtube.QuotaError("quota")

    monkeypatch.setattr(youtube, "search", out_of_quota)
    assert b"start=602" in client.post("/videos", data={"title": "deleting a node"}).data


def test_all_day_deadline_keeps_its_date():
    day = datetime.now(timezone.utc).date() + timedelta(days=3)
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:event-assignment-2\r\n"
           f"DTSTART;VALUE=DATE:{day:%Y%m%d}\r\nSUMMARY:Essay [ENGL 101]\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    item = canvas.parse(ics.encode())[0]
    assert item["all_day"] and item["due"].date() == day


@pytest.mark.parametrize("path", ["/", "/app", "/demo", "/offline", "/sw.js", "/static/manifest.webmanifest"])
def test_pages_load_with_security_headers(path):
    r = web.app.test_client().get(path)
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]


def test_unknown_page():
    r = web.app.test_client().get("/nope")
    assert r.status_code == 404 and b"Page not found" in r.data


def test_hourly_limit(monkeypatch):
    monkeypatch.setattr(web, "HOURLY_LIMIT", 1)
    client = web.app.test_client()
    assert client.post("/videos", data={"title": "one"}).status_code == 200
    assert client.post("/videos", data={"title": "two"}).status_code == 429


def test_cross_site_posts_are_refused():
    r = web.app.test_client().post("/videos", data={"title": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def moment(video, label, title="Linked Lists: Lab Exercises in C"):
    return {"video": video, "start": 0, "title": title, "label": label, "text": f"{title}. {label}"}


@pytest.mark.parametrize("method", ["keyword", "bm25"])
def test_topic_beats_filler_words(method):
    found = [moment("a", "Lab 2: Reverse a list in place"), moment("a", "Lab 1: Build a linked list"),
             moment("b", "Inserting nodes", "Linked list operations"),
             moment("c", "Deletion of a node", "Linked list operations")]
    best = rank.top("Linked Lists. Insert and delete nodes in a linked list", found, method)
    assert {c["video"] for c in best[:2]} == {"b", "c"}
    assert len({c["video"] for c in best}) == 3  # one result per video


def test_word_forms_match():
    assert len({rank._stem(w) for w in ("insert", "inserts", "inserting", "insertion", "inserted")}) == 1
    assert rank._stem("delete") == rank._stem("deletion")


def test_search_words_drop_labels_and_codes():
    assert youtube.topic("Lab 3: Linked Lists", "CMPSCI 122 FA2026-96814") == ("Linked Lists", "CMPSCI 122")
    assert youtube.topic("Homework 4.2", "Calculus I") == ("", "Calculus I")


def test_untitled_homework_still_searches():
    page = web.app.test_client().post("/videos", data={"title": "Homework 5", "course": "Linked lists"}).data
    assert b"youtube-nocookie.com/embed/abc" in page


def test_between_terms_shows_recent_assignments(monkeypatch):
    def feed(*days):
        events = "".join(
            f"BEGIN:VEVENT\r\nUID:event-assignment-{d}\r\n"
            f"DTSTART:{datetime.now(timezone.utc) + timedelta(days=d):%Y%m%dT%H%M%SZ}\r\n"
            f"SUMMARY:Work {d} [CS 1]\r\nEND:VEVENT\r\n" for d in days)
        return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{events}END:VCALENDAR\r\n".encode()

    items, recent = canvas.upcoming_or_recent(feed(-20, -10, -90))
    assert recent and [a["title"] for a in items] == ["Work -10", "Work -20"]
    items, recent = canvas.upcoming_or_recent(feed(-10, 5))
    assert not recent and [a["title"] for a in items] == ["Work 5"]

    class Reply:
        status_code, content = 200, feed(-10)
    monkeypatch.setattr(canvas.requests, "get", lambda *a, **k: Reply)
    page = web.app.test_client().post("/assignments", data={
        "feed": "https://x.instructure.com/feeds/calendars/a.ics"}).data
    assert b"These were due recently" in page and b"Work -10" in page
