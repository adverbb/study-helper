import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from flask import Flask, abort, g, render_template, request

import canvas
import db
import rank
import youtube
from topics import is_task, title_topic, topic_words

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("study")
app = Flask(__name__)
db.init()
DAY = 86400
HOURLY_LIMIT = int(os.getenv("HOURLY_LIMIT", "20"))  # new YouTube searches per visitor
DAILY_LIMIT = int(os.getenv("DAILY_LIMIT", "30"))
SITE_LIMIT = int(os.getenv("SITE_LIMIT", "90"))  # everyone together; YouTube allows about 100
usage = {"at": 0, "data": None}
last_purge = 0
recent, spent, votes_cast, lock = {}, deque(), {}, threading.Lock()
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-src https://www.youtube-nocookie.com; "
                               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}
latencies, counts = deque(maxlen=500), {"requests": 0, "errors": 0, "fallbacks": 0}


def labeling_on():
    """Off by default when hosted, so strangers cannot poison your test set."""
    return os.getenv("LABELING", "0" if os.getenv("RENDER") else "1") == "1"


def visitor():
    """Render sits behind Cloudflare, which sets this header itself."""
    return (os.getenv("RENDER") and request.headers.get("CF-Connecting-IP")) or request.remote_addr


def limit_reached():
    """Protect the shared daily YouTube quota. Returns a message, or None and counts the search."""
    now = time.time()
    with lock:
        while spent and spent[0] < now - DAY:
            spent.popleft()
        for who in [w for w, times in recent.items() if times[-1] < now - DAY]:
            del recent[who]
        times = recent.get(visitor(), deque())
        while times and times[0] < now - DAY:
            times.popleft()
        if sum(t > now - 3600 for t in times) >= HOURLY_LIMIT:
            return "You've hit the hourly search limit. Try again later."
        if len(times) >= DAILY_LIMIT:
            return "You've hit the daily search limit. Try again tomorrow."
        if len(spent) >= SITE_LIMIT:
            raise youtube.QuotaError("Study Helper has used today's searches. Try again tomorrow.")
        times.append(now)
        recent[visitor()] = times
        spent.append(now)


def visitor_key():
    """Hash of the random ID a browser sends, or None if it opted out."""
    sent = request.form.get("visitor", "")
    return hashlib.sha256(sent.encode()).hexdigest()[:32] if re.fullmatch(r"[0-9a-f-]{36}", sent) else None


def count_visit(searches=0):
    try:
        if visitor_key():
            db.count_visit(visitor_key(), searches)
    except Exception:  # counting must never break the app
        log.exception("could not count visit")


def purge_hourly():
    global last_purge
    if time.time() - last_purge > 3600:
        last_purge = time.time()
        db.purge()


@app.template_filter("clock")
def clock(seconds):
    hours, rest = divmod(int(seconds), 3600)
    return f"{hours}:{rest // 60:02}:{rest % 60:02}" if hours else f"{rest // 60}:{rest % 60:02}"


@app.before_request
def start():
    g.start = time.perf_counter()
    if request.method == "POST" and request.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        abort(403)


@app.after_request
def record(response):
    if request.endpoint == "videos":
        latencies.append((time.perf_counter() - g.start) * 1000)
    counts["requests"] += 1
    counts["errors"] += response.status_code >= 500
    response.headers.update(HEADERS)
    if request.endpoint in ("assignments", "videos"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
def health():
    """Checked every few seconds, so it must not keep a serverless database awake."""
    return {"ok": True}


@app.get("/metrics")
def server_metrics():
    s = sorted(latencies)
    pick = lambda p: round(s[int(p * (len(s) - 1))]) if s else None
    return {**counts, "search_p50_ms": pick(0.5), "search_p95_ms": pick(0.95)}


@app.get("/stats")
def stats():
    if time.time() - usage["at"] > 60:
        usage.update(at=time.time(), data=db.usage())
    return render_template("stats.html", **usage["data"])


@app.get("/")
def home():
    return render_template("landing.html")


@app.get("/app")
def tool():
    return render_template("app.html", items=None)


@app.get("/privacy")
def privacy():
    return render_template("privacy.html")


@app.get("/sw.js")
def service_worker():
    return app.send_static_file("sw.js")  # served from / so it covers the whole site


@app.get("/offline")
def offline():
    return render_template("message.html", heading="You're offline",
                           text="Study Helper needs a connection to load assignments and videos.")


@app.errorhandler(404)
def missing(_):
    return render_template("message.html", heading="Page not found",
                           text="That address doesn't lead anywhere.", link=True), 404


@app.errorhandler(500)
def broken(_):
    return render_template("message.html", heading="Something broke",
                           text="The error was logged. Try again in a minute.", link=True), 500


@app.get("/demo")
def demo():
    now = datetime.now(timezone.utc)
    samples = [("Linked Lists Lab", "Data Structures", "Insert and delete nodes in a linked list"),
               ("Chain Rule Homework", "Calculus I", "Differentiate composite functions")]
    items = [{"title": t, "course": c, "text": x, "due": now + timedelta(days=n + 2)}
             for n, (t, c, x) in enumerate(samples)]
    return render_template("app.html", items=items, demo=True)


@app.post("/assignments")
def assignments():
    try:
        items, recent = canvas.fetch(request.form["feed"])
    except (ValueError, OSError) as e:
        return render_template("app.html", items=None, error=str(e))
    for a in items:
        a["task"], a["guess"] = is_task(a["title"], a["course"]), None
        if not a["task"] and not title_topic(youtube.topic(a["title"], "")[0], a["course"]):
            a["guess"] = topic_words(a["text"], skip=a["course"])  # may be empty; the student confirms it
    count_visit()
    return render_template("app.html", items=items, recent=recent)


def best(query, candidates):
    method = os.getenv("RANKER", "hybrid")
    try:
        return rank.top(query, candidates, method)
    except Exception:  # model missing or out of memory: stay up with BM25
        log.exception("ranker %s failed", method)
        counts["fallbacks"] += 1
        return rank.top(query, candidates, "bm25")


def remember(found):
    try:
        db.put_moments(found, rank.embed([m["text"] for m in found]))
    except Exception:
        log.exception("could not store embeddings")


@app.post("/videos")
def videos():
    title, course, text = (request.form.get(k, "")[:1500] for k in ("title", "course", "text"))
    subject, class_name = youtube.topic(title, course)
    if request.form.get("typed"):
        subject = title.strip()
    elif not title_topic(subject, course):  # "Homework 5": offer a guess, but never search on one
        guess = "" if is_task(title, course) else topic_words(text, skip=course)
        return render_template("videos.html", ask=True, course=course, guess=guess)
    query = f"{subject} {class_name}".strip()
    # The course finds the right videos. Only the assignment itself picks the chapter.
    full = f"{subject}. {topic_words(text, limit=40, skip=course)}".strip(" .")
    purge_hourly()
    count_visit(searches=1)
    try:
        if not os.getenv("YOUTUBE_API_KEY"):
            raise ValueError("Set YOUTUBE_API_KEY first (see README).")
        fresh = db.get_search(query) is None
        blocked = limit_reached() if fresh else None
        if blocked:
            return render_template("videos.html", error=blocked), 429
        found = rank.moments(youtube.search(query))
        if fresh and found:
            if os.getenv("RANKER") == "bm25":
                db.put_moments(found, [[0.0] * db.DIM] * len(found))  # text only
            else:
                remember(found)
    except youtube.QuotaError as e:
        try:  # search everything seen before
            if os.getenv("RANKER") == "bm25":
                stored = db.all_moments()
                found = rank.top(full, stored, "bm25", k=40, per_video=40)
            else:
                found = db.nearest(rank.embed([full])[0])
        except Exception:
            log.exception("fallback search failed")
            found = []
        if not found:
            return render_template("videos.html", error=str(e))
    except (ValueError, OSError) as e:
        return render_template("videos.html", error=str(e))
    if os.getenv("RANKER") == "bm25":  # better to show nothing than a video that shares only one of the topic's words
        wanted = set(rank._words(title_topic(subject, course) or subject))
        found = [m for m in found if len(wanted & set(rank._words(m["text"]))) >= min(2, len(wanted))]
    return render_template("videos.html", results=best(full, found), query=full,
                           found=found, labeling=labeling_on(), course=course, search=query)


@app.post("/vote")
def vote():
    form = request.form
    query, moment = form.get("query", "")[:200], form.get("moment", "")
    if not query or not re.fullmatch(r"[\w-]{1,20}:\d{1,6}", moment) \
            or form.get("helpful") not in ("0", "1") or form.get("position") not in ("1", "2", "3"):
        abort(400)
    with lock:
        now = time.time()
        for who in [w for w, times in votes_cast.items() if times[-1] < now - 3600]:
            del votes_cast[who]
        times = votes_cast.setdefault(visitor(), deque(maxlen=60))
        if len(times) == 60 and times[0] > now - 3600:
            abort(429)
        times.append(now)
    who = visitor_key() or visitor() or ""
    vote_id = hashlib.sha256(f"{who}|{query}|{moment}".encode()).hexdigest()  # one vote each, not linked to a person
    db.save_vote(vote_id, query, moment, int(form["position"]), int(form["helpful"]), os.getenv("RANKER", "hybrid"))
    return "", 204


@app.post("/label")
def label():
    """Show every candidate, shuffled, so the test set does not favor any ranker."""
    if not labeling_on():
        abort(404)
    query, found = request.form["query"], json.loads(request.form["candidates"])
    random.shuffle(found)
    return render_template("label.html", query=query, found=found)


@app.post("/label/save")
def label_save():
    if not labeling_on():
        abort(404)
    found = json.loads(request.form["candidates"])
    db.save_label(request.form["query"], found, request.form.getlist("relevant"))
    return render_template("message.html", heading="Saved",
                           text=f"{len(db.labels())} assignments labeled so far. You can close this tab.")


if __name__ == "__main__":
    app.run(port=5000)
