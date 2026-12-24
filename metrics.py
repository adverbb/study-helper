import hashlib

import rank


def is_test(query):
    """Stable 30% hold-out, shared by train.py and eval.py."""
    return int(hashlib.sha1(query.encode()).hexdigest(), 16) % 10 < 3


def key(c):
    return f'{c["video"]}:{c["start"]}'


def evaluate(rows, method, k=3):
    rows = [r for r in rows if r["relevant"]]
    recall = mrr = 0.0
    for r in rows:
        order = rank.rank(r["query"], [c["text"] for c in r["candidates"]], method)
        hits = [key(r["candidates"][i]) in r["relevant"] for i in order]
        recall += sum(hits[:k]) / min(k, len(set(r["relevant"])))
        mrr += next((1 / (n + 1) for n, hit in enumerate(hits) if hit), 0)
    n = len(rows) or 1
    return recall / n, mrr / n, len(rows)
