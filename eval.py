"""python eval.py [--test] [method ...]   --test scores only the held-out queries."""
import sys

import db
import rank
from metrics import evaluate, is_test

db.init()
rows = db.labels()
if "--test" in sys.argv:
    rows = [r for r in rows if is_test(r["query"])]
if not any(r["relevant"] for r in rows):
    raise SystemExit("No labeled queries yet. Use 'Label results' in the app.")
print(f"{'method':8} {'recall@3':>9} {'MRR':>6}   queries")
for method in [a for a in sys.argv[1:] if a != "--test"] or rank.METHODS:
    recall, mrr, n = evaluate(rows, method)
    print(f"{method:8} {recall:9.3f} {mrr:6.3f}   {n}")
