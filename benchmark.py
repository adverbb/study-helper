"""python benchmark.py   Times current code against the first version of the same step.

Uses generated chapters, so it needs no API key. It measures speed, not search quality;
eval.py measures quality once there are labels.
"""
import json
import math
import os
import random
import statistics
import tempfile
import time
from collections import Counter
from pathlib import Path

folder = tempfile.TemporaryDirectory()
os.environ["SQLITE_PATH"] = str(Path(folder.name) / "bench.db")
os.environ.pop("DATABASE_URL", None)

import db  # noqa: E402
import rank  # noqa: E402

VIDEOS, CHAPTERS, RUNS = 25, 15, 15
WORDS = ("insert delete node linked list tree graph search sort hash table stack queue array pointer "
         "derivative integral limit chain rule product function composite matrix vector proof").split()


def bm25_v1(query, texts, k1=1.5, b=0.75):
    """First version: re-read the query for every chapter."""
    docs = [Counter(rank._words(t)) for t in texts]
    average = sum(sum(d.values()) for d in docs) / len(docs) or 1
    df = Counter(w for d in docs for w in d)
    scores = []
    for d in docs:
        length = sum(d.values())
        scores.append(sum(
            math.log(1 + (len(docs) - df[w] + 0.5) / (df[w] + 0.5))
            * d[w] * (k1 + 1) / (d[w] + k1 * (1 - b + b * length / average))
            for w in set(rank._words(query)) if w in d))
    return scores


def store_v1(moments, vectors):
    """First version: one connection and commit per chapter."""
    for m, v in zip(moments, vectors):
        db.run("INSERT INTO moments VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE "
               "SET data = excluded.data, embedding = excluded.embedding, at = excluded.at",
               (f'{m["video"]}:{m["start"]}', json.dumps(m), json.dumps([float(x) for x in v]), int(time.time())))


def median_ms(step, reset=lambda: None):
    times = []
    for _ in range(RUNS):
        reset()
        start = time.perf_counter()
        step()
        times.append((time.perf_counter() - start) * 1000)
    return statistics.median(times)


def main():
    random.seed(0)
    db.init()
    moments = [{"video": f"v{v}", "start": c * 60, "text": " ".join(random.choices(WORDS, k=12))}
               for v in range(VIDEOS) for c in range(CHAPTERS)]
    texts = [m["text"] for m in moments]
    vectors = [[0.0] * db.DIM] * len(moments)
    query = " ".join(random.choices(WORDS, k=150))  # a full assignment description
    assert list(rank.bm25(query, texts)) == bm25_v1(query, texts)  # same scores, only faster

    def clear():
        db.run("DELETE FROM moments")

    print(f"{len(moments)} chapters, median of {RUNS} runs")
    for name, before, after in (
        ("Rank chapters (BM25)", median_ms(lambda: bm25_v1(query, texts)), median_ms(lambda: rank.bm25(query, texts))),
        ("Store chapters (SQLite)", median_ms(lambda: store_v1(moments, vectors), clear),
         median_ms(lambda: db.put_moments(moments, vectors), clear)),
    ):
        print(f"{name:24} {before:8.1f} ms -> {after:6.1f} ms   {100 * (1 - after / before):.0f}% less time")


if __name__ == "__main__":
    main()
