"""Storage: Postgres + pgvector if DATABASE_URL is set, otherwise a local SQLite file."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

DIM = 384  # bge-small
MAX_AGE = 30 * 86400  # YouTube API data may not be kept longer without refreshing


def _pg():
    return os.getenv("DATABASE_URL")


@contextmanager
def connect():
    if _pg():
        import psycopg
        with psycopg.connect(_pg()) as con:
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


def purge():
    for table in ("searches", "moments"):
        run(f"DELETE FROM {table} WHERE at < ?", (int(time.time()) - MAX_AGE,))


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
