"""Storage: Postgres + pgvector if DATABASE_URL is set, otherwise a local SQLite file."""
import atexit
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import numpy as np

DIM = 384  # bge-small
MAX_AGE = 30 * 86400  # YouTube API data may not be kept longer without refreshing


def _pg():
    return os.getenv("DATABASE_URL")


@lru_cache(maxsize=1)
def _pool(url):
    """Reuses connections, and drops idle ones so a serverless database can sleep."""
    from psycopg_pool import ConnectionPool
    pool = ConnectionPool(url, min_size=0, max_size=4, max_idle=60, timeout=15, open=True,
                          check=ConnectionPool.check_connection, kwargs={"prepare_threshold": None})
    atexit.register(pool.close)
    return pool


@contextmanager
def connect():
    if _pg():
        with _pool(_pg()).connection() as con:
            yield con
    else:
        con = sqlite3.connect(os.getenv("SQLITE_PATH", str(Path(__file__).with_name("study.db"))))
        try:
            with con:
                yield con
        finally:
            con.close()


def run(sql, args=()):
    with connect() as con:
        cur = con.execute(sql.replace("?", "%s") if _pg() else sql, args)
        return cur.fetchall() if cur.description else []


def init():
    if _pg():
        run("CREATE EXTENSION IF NOT EXISTS vector")
    vec = f"vector({DIM})" if _pg() else "TEXT"
    run("CREATE TABLE IF NOT EXISTS searches (query TEXT PRIMARY KEY, videos TEXT, at BIGINT)")
    run(f"CREATE TABLE IF NOT EXISTS moments (id TEXT PRIMARY KEY, data TEXT, embedding {vec}, at BIGINT)")
    run("CREATE TABLE IF NOT EXISTS labels (query TEXT PRIMARY KEY, candidates TEXT, relevant TEXT)")
    run("CREATE TABLE IF NOT EXISTS activity (week TEXT, visitor TEXT, searches INTEGER, PRIMARY KEY (week, visitor))")
    run("CREATE TABLE IF NOT EXISTS votes (id TEXT PRIMARY KEY, week TEXT, query TEXT, moment TEXT, "
        "position INTEGER, helpful INTEGER, ranker TEXT, at BIGINT)")


def purge():
    for table in ("searches", "moments"):
        run(f"DELETE FROM {table} WHERE at < ?", (int(time.time()) - MAX_AGE,))
    # Old votes keep only the yes or no. Old visits keep only the count.
    run("UPDATE votes SET query = NULL, moment = NULL WHERE at < ? AND query IS NOT NULL",
        (int(time.time()) - MAX_AGE,))
    for week, visitor in run("SELECT week, visitor FROM activity WHERE week < ? AND visitor NOT LIKE 'old-%'"
                             .replace("%", "%%" if _pg() else "%"), (week_of(time.time() - 90 * 86400),)):
        run("UPDATE activity SET visitor = ? WHERE week = ? AND visitor = ?", (f"old-{uuid4().hex}", week, visitor))


def get_search(query):
    rows = run("SELECT videos FROM searches WHERE query = ? AND at >= ?",
               (query, int(time.time()) - MAX_AGE))
    return json.loads(rows[0][0]) if rows else None


def put_search(query, videos):
    run("INSERT INTO searches VALUES (?, ?, ?) ON CONFLICT (query) DO UPDATE "
        "SET videos = excluded.videos, at = excluded.at", (query, json.dumps(videos), int(time.time())))


def put_moments(moments, vectors):
    sql = ("INSERT INTO moments VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE "
           "SET data = excluded.data, embedding = excluded.embedding, at = excluded.at")
    now = int(time.time())
    rows = [(f'{m["video"]}:{m["start"]}', json.dumps(m), json.dumps([float(x) for x in v]), now)
            for m, v in zip(moments, vectors)]
    with connect() as con:  # one transaction, since a search can store hundreds of rows
        con.cursor().executemany(sql.replace("?", "%s") if _pg() else sql, rows)


def nearest(vector, n=40):
    """Closest stored moments. Used when the YouTube quota runs out."""
    v = [float(x) for x in vector]
    if _pg():
        rows = run("SELECT data FROM moments ORDER BY embedding <=> ?::vector LIMIT ?", (json.dumps(v), n))
        return [json.loads(r[0]) for r in rows]
    rows = run("SELECT data, embedding FROM moments")
    if not rows:
        return []
    sims = np.array([json.loads(r[1]) for r in rows]) @ np.array(v)
    return [json.loads(rows[i][0]) for i in np.argsort(-sims)[:n]]


def all_moments():
    return [json.loads(r[0]) for r in run("SELECT data FROM moments")]


def save_label(query, candidates, relevant):
    run("INSERT INTO labels VALUES (?, ?, ?) ON CONFLICT (query) DO UPDATE "
        "SET candidates = excluded.candidates, relevant = excluded.relevant",
        (query, json.dumps(candidates), json.dumps(relevant)))


def labels():
    return [{"query": q, "candidates": json.loads(c), "relevant": json.loads(r)}
            for q, c, r in run("SELECT query, candidates, relevant FROM labels ORDER BY query")]


def week_of(seconds):
    """Monday of that week, UTC, as YYYY-MM-DD."""
    day = datetime.fromtimestamp(seconds, timezone.utc).date()
    return str(day - timedelta(days=day.weekday()))


def count_visit(visitor, searches):
    run("INSERT INTO activity VALUES (?, ?, ?) ON CONFLICT (week, visitor) DO UPDATE "
        "SET searches = activity.searches + excluded.searches", (week_of(time.time()), visitor, searches))


def save_vote(vote_id, query, moment, position, helpful, ranker):
    now = int(time.time())
    run("INSERT INTO votes VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE "
        "SET helpful = excluded.helpful, at = excluded.at",
        (vote_id, week_of(now), query, moment, position, helpful, ranker, now))


def vote_pairs():
    """(query, chapter text, helpful) for votes whose chapter is still cached."""
    return [(q, json.loads(d)["text"], float(h)) for q, d, h in run(
        "SELECT v.query, m.data, v.helpful FROM votes v JOIN moments m ON m.id = v.moment ORDER BY v.id")]


def usage(weeks=12):
    """Numbers for the public stats page."""
    this, last = week_of(time.time()), week_of(time.time() - 7 * 86400)
    votes = {w: (int(yes), n) for w, yes, n in run("SELECT week, SUM(helpful), COUNT(*) FROM votes GROUP BY week")}
    people = {w: (n, int(s)) for w, n, s in run("SELECT week, COUNT(*), SUM(searches) FROM activity GROUP BY week")}
    returned = run("SELECT COUNT(*) FROM activity a JOIN activity b ON a.visitor = b.visitor "
                   "WHERE a.week = ? AND b.week = ?", (this, last))[0][0]
    first = run("SELECT SUM(helpful), COUNT(*) FROM votes WHERE position = 1")[0]
    return {"people": people.get(this, (0, 0))[0], "returned": returned, "searches": people.get(this, (0, 0))[1],
            "yes": sum(v[0] for v in votes.values()), "votes": sum(v[1] for v in votes.values()),
            "first_yes": int(first[0] or 0), "first_votes": first[1], "lasting": bool(_pg()),
            "weeks": [(w, *people.get(w, (0, 0)), *votes.get(w, (0, 0)))
                      for w in sorted(people.keys() | votes.keys(), reverse=True)[:weeks]]}
