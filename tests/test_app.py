"""Models and YouTube are faked, so tests need no network or keys."""
import html
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
import requests

sys.path.insert(0, str(Path(__file__).parents[1]))
os.environ["SQLITE_PATH"] = "/tmp/study-test.db"
os.environ.pop("DATABASE_URL", None)
if os.getenv("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import app as web  # noqa: E402
import canvas, db, metrics, rank, topics, youtube  # noqa: E402,E401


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
    web.spent.clear()
    web.votes_cast.clear()
    web.usage["at"] = 0
    for table in ("searches", "moments", "labels", "activity", "votes"):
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
    page = client.post("/videos", data={"title": "Deleting a node lab", "text": ""}).data.decode()
    assert "start=602" in page
    form = {k: html.unescape(re.search(f'name="{k}" value="([^"]*)"', page).group(1))
            for k in ("query", "candidates")}
    assert b"Tick every" in client.post("/label", data=form).data
    assert client.post("/label/save", data={**form, "relevant": "abc:602"}).status_code == 200
    assert metrics.evaluate(db.labels(), "bm25") == (1.0, 1.0, 1)
    assert client.get("/health").json == {"ok": True}
    assert client.get("/metrics").json["search_p50_ms"] is not None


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
    client.post("/videos", data={"title": "Deleting a node lab", "text": ""})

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
    assert client.post("/videos", data={"title": "Recursion"}).status_code == 200
    assert client.post("/videos", data={"title": "Hash tables"}).status_code == 429


def test_cross_site_posts_are_refused():
    r = web.app.test_client().post("/videos", data={"title": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


class Reply:
    """Stands in for a streamed requests response."""
    status_code = 200

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def iter_content(self, size):
        return (self.body[i:i + size] for i in range(0, len(self.body), size))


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
    assert youtube.topic("Recursion Lab Fall 2026", "")[0] == "Recursion"


def test_vague_title_offers_a_guess_but_never_searches(monkeypatch):
    asked = []
    monkeypatch.setattr(youtube, "search", lambda q: asked.append(q) or [VIDEO])
    client = web.app.test_client()
    page = client.post("/videos", data={"title": "Homework 5", "course": "Calculus I",
                                        "text": "Complete problems 1-10 on the chain rule. Submit by Friday."}).data
    assert b'value="chain rule"' in page and asked == []
    client.post("/videos", data={"title": "Linked Lists Lab", "course": "CS", "text": "Submit on Canvas"})
    assert asked == ["Linked Lists CS"]


def test_no_topic_asks_instead_of_searching(monkeypatch):
    monkeypatch.setattr(youtube, "search", lambda q: pytest.fail("spent quota on a guess"))
    page = web.app.test_client().post("/videos", data={
        "title": "Homework 5", "course": "Calculus I", "text": "See the attached PDF."}).data
    assert b"type the topic" in page and b"iframe" not in page


def test_typed_topic_is_used_as_is(monkeypatch):
    asked = []
    monkeypatch.setattr(youtube, "search", lambda q: asked.append(q) or [VIDEO])
    web.app.test_client().post("/videos", data={"title": "C", "course": "CS 1", "typed": "1"})
    web.app.test_client().post("/videos", data={"title": "AI Essay", "course": "ENGL"})
    assert asked == ["C CS 1", "AI Essay ENGL"]


def test_kids_videos_are_skipped(monkeypatch):
    monkeypatch.undo()
    def item(i, kids):
        return {"id": i, "status": {"madeForKids": kids},
                "snippet": {"title": i, "channelTitle": "c", "description": ""}}
    replies = {"search": [{"id": {"videoId": "a"}}, {"id": {"videoId": "b"}}],
               "videos": [item("a", True), item("b", False)]}
    monkeypatch.setattr(youtube, "_get", lambda path, **k: replies[path])
    db.run("DELETE FROM searches")
    assert [v["id"] for v in youtube.search("kids check")] == ["b"]


def test_privacy_page_has_what_youtube_requires():
    client = web.app.test_client()
    page = client.get("/privacy").data
    for needed in (b"YouTube API Services", b"https://www.google.com/policies/privacy",
                   b"https://www.youtube.com/t/terms", b"agree to this page and to be bound"):
        assert needed in page
    for path in ("/", "/app", "/demo"):
        assert b'href="/privacy"' in client.get(path).data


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

    monkeypatch.setattr(canvas.requests, "get", lambda *a, **k: Reply(feed(-10)))
    page = web.app.test_client().post("/assignments", data={
        "feed": "https://x.instructure.com/feeds/calendars/a.ics"}).data
    assert b"These were due recently" in page and b"Work -10" in page


@pytest.mark.parametrize("path", ["/", "/app", "/demo", "/privacy", "/offline", "/stats"])
def test_pages_work_under_the_content_security_policy(path):
    page = web.app.test_client().get(path).data.decode()
    assert 'style="' not in page and "<style" not in page  # blocked by the policy
    assert all("src=" in tag for tag in re.findall(r"<script[^>]*>", page))


@pytest.mark.parametrize("url", [
    "https://evil.example\\@x.instructure.com/feeds/calendars/a.ics",
    "https://x.instructure.com@evil.example/feeds/calendars/a.ics",
    "https://x.instructure.com:8443/feeds/calendars/a.ics",
    "https://evil.example/?x.instructure.com/feeds/calendars/a.ics",
    "http://x.instructure.com/feeds/calendars/a.ics"])
def test_only_real_canvas_links_are_fetched(url):
    with pytest.raises(ValueError):
        canvas.check_url(url)
    canvas.check_url("https://coc.instructure.com/feeds/calendars/user_aB3.ics")


def test_connection_errors_never_show_the_api_key(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv("YOUTUBE_API_KEY", "SECRET")

    def fail(url, params, **_):
        raise requests.ConnectionError(f"{url}?key={params['key']}")
    monkeypatch.setattr(youtube.requests, "get", fail)
    page = web.app.test_client().post("/videos", data={"title": "Stoichiometry"}).data
    assert b"Could not reach YouTube" in page and b"SECRET" not in page


def test_huge_calendar_is_refused(monkeypatch):
    monkeypatch.setattr(canvas, "MAX_BYTES", 1000)
    monkeypatch.setattr(canvas.requests, "get", lambda *a, **k: Reply(b"x" * 100_000))
    with pytest.raises(ValueError, match="too large"):
        canvas.fetch("https://x.instructure.com/feeds/calendars/a.ics")


def test_bad_events_do_not_lose_the_calendar():
    due = f"{datetime.now(timezone.utc) + timedelta(days=2):%Y%m%dT%H%M%S}"
    starts = [f"DTSTART:{due}Z", f"DTSTART:{due}", f"DTSTART;TZID=Nowhere/Fake:{due}", "DTSTART:garbage",
              f"DTSTART:{due}Z\r\nDTSTART:{due}Z"]
    events = "".join(f"BEGIN:VEVENT\r\nUID:event-assignment-{i}\r\n{s}\r\nSUMMARY:Work {i} [CS]\r\nEND:VEVENT\r\n"
                     for i, s in enumerate(starts))
    titles = {a["title"] for a in canvas.parse(f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{events}END:VCALENDAR\r\n".encode())}
    assert {"Work 0", "Work 1"} <= titles
    with pytest.raises(ValueError):
        canvas.parse(b"<html>not a calendar</html>")


@pytest.mark.parametrize("reply", [None, [], [{}], [{"id": None}]])
def test_odd_youtube_replies_are_not_a_crash(monkeypatch, reply):
    monkeypatch.undo()
    monkeypatch.setenv("YOUTUBE_API_KEY", "x")
    monkeypatch.setattr(youtube.requests, "get", lambda *a, **k: type(
        "R", (), {"status_code": 200, "json": lambda self: {"items": reply}})())
    assert web.app.test_client().post("/videos", data={"title": f"Osmosis {reply}"}).status_code == 200


def test_site_wide_limit(monkeypatch):
    monkeypatch.setattr(web, "SITE_LIMIT", 1)
    client = web.app.test_client()
    client.post("/videos", data={"title": "Recursion"})
    page = client.post("/videos", data={"title": "Osmosis"}).data
    assert len(web.spent) == 1 and b"start=" in page  # falls back to saved results


@pytest.mark.parametrize("title, course, text, query, guess", [
    ("Unit Circle", "MATH 102", "", "Unit Circle MATH 102", None),
    ("Lab Safety", "CHEM 201", "", "Lab Safety CHEM 201", None),
    ("Spring Constants Lab", "PHYS 220", "", "Spring Constants PHYS 220", None),
    ("Lab Report 5", "PHYS 220", "Hooke's law and spring constants.", None, "Hooke&#39;s law spring constants"),
    ("Quiz 3", "SPAN 101", "El pretérito y el imperfecto", None, "pretérito imperfecto"),
    ("Fall 2026 Homework", "MATH 211", "", None, ""),
    ("Section 3.4-3.6", "MATH 211", "Access MyLab Math through the left navigation. Unlimited attempts.", None, "")])
def test_messy_titles(monkeypatch, title, course, text, query, guess):
    asked = []
    monkeypatch.setattr(youtube, "search", lambda q: asked.append(q) or [VIDEO])
    page = web.app.test_client().post("/videos", data={"title": title, "course": course, "text": text}).data.decode()
    assert asked == ([query] if query else [])
    assert guess is None or f'value="{guess}" placeholder' in page


@pytest.mark.parametrize("text, expected", [
    ("Intro 0:00\nPower rule (2:15)", [(0, "Intro"), (135, "Power rule")]),
    ("1. 0:00 Intro\n2. 1:02:03 Practice", [(0, "Intro"), (3723, "Practice")]),
    ("0:00 - 2:15 Intro\n[2:15] Limits", [(0, "Intro"), (135, "Limits")]),
    ("7:30 PM ET live every Monday", []),
    ("Live at 7:30", [])])
def test_chapter_formats(text, expected):
    assert [(c["start"], c["label"]) for c in youtube.chapters(text)] == expected


ME, FRIEND = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


def test_people_are_counted_once_a_week_and_can_opt_out():
    client = web.app.test_client()
    for who in (ME, ME, FRIEND, "", "not-an-id"):
        client.post("/videos", data={"title": "Recursion", "visitor": who})
    seen = db.usage()
    assert (seen["people"], seen["searches"], seen["returned"]) == (2, 3, 0)
    assert ME not in str(db.run("SELECT * FROM activity"))
    last = db.week_of(time.time() - 7 * 86400)
    db.run("INSERT INTO activity SELECT ?, visitor, 1 FROM activity WHERE searches = 2", (last,))
    assert db.usage()["returned"] == 1
    assert b"People this week" in client.get("/stats").data


def test_votes_can_change_but_not_stack():
    client = web.app.test_client()
    form = {"query": "Recursion", "moment": "abc:135", "position": "1", "visitor": ME}
    for helpful in ("1", "1", "0"):
        assert client.post("/vote", data={**form, "helpful": helpful}).status_code == 204
    client.post("/vote", data={**form, "helpful": "1", "visitor": FRIEND})
    assert (db.usage()["first_yes"], db.usage()["first_votes"]) == (1, 2)
    db.put_moments([{"video": "abc", "start": 135, "text": "Base case"}], [[0.0] * db.DIM])
    assert sorted(db.vote_pairs()) == [("Recursion", "Base case", 0.0), ("Recursion", "Base case", 1.0)]
    for bad in ({"moment": "<script>"}, {"helpful": "9"}, {"position": "x"}, {"query": ""}):
        assert client.post("/vote", data={**form, "helpful": "1", **bad}).status_code == 400


def test_votes_are_rate_limited():
    client = web.app.test_client()
    form = {"query": "q", "moment": "abc:1", "position": "1", "helpful": "1"}
    codes = [client.post("/vote", data=form).status_code for _ in range(61)]
    assert codes[:60] == [204] * 60 and codes[60] == 429


def test_old_records_lose_their_details_but_keep_the_count():
    old = int(time.time()) - 100 * 86400
    db.run("INSERT INTO votes VALUES ('a', ?, 'chain rule', 'abc:1', 1, 1, 'bm25', ?)", (db.week_of(old), old))
    db.run("INSERT INTO activity VALUES (?, 'someone', 4)", (db.week_of(old),))
    db.purge()
    assert db.run("SELECT query, moment, helpful FROM votes") == [(None, None, 1)]
    [(visitor, searches)] = db.run("SELECT visitor, searches FROM activity")
    assert visitor.startswith("old-") and searches == 4


def test_counting_failure_does_not_break_search(monkeypatch):
    monkeypatch.setattr(db, "count_visit", lambda *a: 1 / 0)
    page = web.app.test_client().post("/videos", data={"title": "Recursion", "visitor": ME})
    assert page.status_code == 200 and b"Did this help?" in page.data


@pytest.mark.parametrize("title, task", [
    ("Fall 2026 Activity 2", True), ("Fall 2026 Activity #2", True), ("Activity Report", True),
    ("Syllabus Agreement", True), ("Week 3 Attendance", True), ("Spring Survey", True), ("Event Reflection 1", True),
    ("Lab Report 5", False), ("Homework 5", False), ("Chain Rule Activity", False), ("Enzyme Activity", False),
    ("Cold War Reflection", False), ("zyBooks 4.1 Participation Activities", False), ("Quadratic Forms", False)])
def test_things_to_turn_in_are_not_study_topics(title, task):
    assert topics.is_task(title) is task


def test_turn_in_work_gets_no_suggestions(monkeypatch):
    monkeypatch.setattr(youtube, "search", lambda q: pytest.fail("searched for a task"))
    due = datetime.now(timezone.utc) + timedelta(days=3)
    item = {"title": "Fall 2026 Activity 2", "course": "MESA", "due": due, "all_day": False,
            "text": "Upload photos from the workshop you attended."}
    monkeypatch.setattr(canvas, "fetch", lambda url: ([item], False))
    client = web.app.test_client()
    page = client.post("/assignments", data={"feed": "x"}).data
    assert b"something to turn in" in page and b"Find videos" not in page
    assert b"iframe" not in client.post("/videos", data={k: item[k] for k in ("title", "course", "text")}).data


def test_unrelated_and_music_videos_are_dropped(monkeypatch):
    monkeypatch.setenv("RANKER", "bm25")
    monkeypatch.setattr(youtube, "search", lambda q: [{**VIDEO, "title": "Autumn hits", "description": ""}])
    page = web.app.test_client().post("/videos", data={"title": "Osmosis"}).data
    assert b"No close match" in page and b"iframe" not in page
    near = [{**VIDEO, "id": "x", "title": "Golden rule", "description": ""},
            {**VIDEO, "id": "y", "title": "Chain rule examples", "description": ""}]
    monkeypatch.setattr(youtube, "search", lambda q: near)
    page = web.app.test_client().post("/videos", data={"title": "Chain Rule"}).data
    assert b"embed/y" in page and b"embed/x" not in page  # sharing one word of two is not enough
    monkeypatch.undo()

    def item(i, category):
        return {"id": i, "snippet": {"title": i, "channelTitle": "c", "description": "", "categoryId": category}}
    replies = {"search": [{"id": {"videoId": "a"}}], "videos": [item("song", "10"), item("lesson", "27")]}
    monkeypatch.setattr(youtube, "_get", lambda path, **k: replies[path])
    db.run("DELETE FROM searches")
    assert [v["id"] for v in youtube.search("osmosis")] == ["lesson"]
    assert len(youtube.search("music theory intervals")) == 2
