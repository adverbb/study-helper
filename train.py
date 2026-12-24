"""Fine-tune the reranker on your labels. Held-out queries are never trained on."""
import argparse

from datasets import Dataset
from sentence_transformers.cross_encoder import CrossEncoder, CrossEncoderTrainer, CrossEncoderTrainingArguments
from sentence_transformers.cross_encoder.losses import BinaryCrossEntropyLoss

import db
from metrics import is_test, key

p = argparse.ArgumentParser()
p.add_argument("--base", default="cross-encoder/ms-marco-MiniLM-L-6-v2")
p.add_argument("--out", default="reranker-ft")
p.add_argument("--epochs", type=float, default=2)
p.add_argument("--min-queries", type=int, default=30)
a = p.parse_args()

db.init()
rows = [r for r in db.labels() if r["relevant"] and not is_test(r["query"])]
votes = [v for v in db.vote_pairs() if not is_test(v[0])]  # "Did this help?" answers from the site
queries = len({r["query"] for r in rows} | {v[0] for v in votes})
if queries < a.min_queries:
    raise SystemExit(f"Only {queries} training queries. Label at least {a.min_queries} first.")
pairs = [(r["query"], c["text"], float(key(c) in r["relevant"])) for r in rows for c in r["candidates"]] + votes
data = Dataset.from_dict({"query": [x[0] for x in pairs], "passage": [x[1] for x in pairs],
                          "label": [x[2] for x in pairs]})
positives = sum(x[2] for x in pairs)
model = CrossEncoder(a.base, num_labels=1)
import torch  # weight the rare positive examples up
loss = BinaryCrossEntropyLoss(model, pos_weight=torch.tensor((len(pairs) - positives) / positives))
args = CrossEncoderTrainingArguments(output_dir=a.out + "-checkpoints", num_train_epochs=a.epochs,
                                     per_device_train_batch_size=16, learning_rate=2e-5,
                                     warmup_steps=0.1, save_strategy="no", report_to="none", seed=0)
CrossEncoderTrainer(model=model, args=args, train_dataset=data, loss=loss).train()
model.save_pretrained(a.out)
print(f"Saved to {a.out}. Compare on held-out queries:\n"
      f"  python eval.py --test rerank\n  then set RERANKER_PATH={a.out} and run it again.")
