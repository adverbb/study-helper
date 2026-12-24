# Study Helper

[![test](https://github.com/adverbb/study-helper/actions/workflows/test.yml/badge.svg)](https://github.com/adverbb/study-helper/actions/workflows/test.yml)

**The right minute of the right video for each Canvas assignment.**

**[Open the live app](https://study-helper-dm0s.onrender.com)** · [Try the demo](https://study-helper-dm0s.onrender.com/demo)

<sub>Hosted on a free server, so the first visit can take about a minute to wake up.</sub>

Paste your Canvas calendar link and Study Helper lists what's due in the next 30 days. Pick an assignment and it searches YouTube, splits the results into chapters, ranks every chapter against the assignment, and starts the video there.

![Study Helper landing page](docs/landing.png)

## Features

- **Chapter-level search.** Ranks individual moments inside videos, not just whole videos, and shows the best moment from each.
- **No account.** The calendar link stays in your browser. The server uses it to load assignments and does not store it.
- **Five ranking methods.** TF-IDF, BM25, embeddings, hybrid fusion and a cross-encoder reranker, compared with one command.
- **Keeps working under failure.** If a model fails it drops to BM25. If the YouTube quota runs out it searches results it has already seen.
- **Installable.** Add it to your phone or desktop as an app.

<p><img src="docs/demo.png" alt="Demo assignments" width="640"></p>

## How it works

```mermaid
flowchart LR
  A[Canvas calendar feed] --> B[Parse assignments]
  B --> C[YouTube search<br>cached 30 days]
  C --> D[Split into chapters]
  D --> E[BM25]
  D --> F[Embeddings<br>bge-small]
  E --> G[Reciprocal rank fusion]
  F --> G
  G --> H[Cross-encoder reranker<br>top 20]
  H --> I[Top 3 moments]
```

`RANKER` decides how far down that pipeline a request goes:

| `RANKER` | What it does | Loads a model |
| --- | --- | --- |
| `keyword` | TF-IDF cosine similarity | No |
| `bm25` | BM25, used by the Render setup | No |
| `embed` | Semantic similarity with `bge-small-en-v1.5` | Yes |
| `hybrid` | BM25 and embeddings, fused. Local default | Yes |
| `rerank` | Hybrid, then a MiniLM cross-encoder on the top 20 | Yes |

**Stack:** Python, Flask, scikit-learn, FastEmbed, SQLite or Postgres with pgvector, GitHub Actions, Render.

## Run it locally

1. In [Google Cloud Console](https://console.cloud.google.com), enable **YouTube Data API v3** and create an API key.
2. Install and start:

   ```bash
   pip install -r requirements.txt
   export YOUTUBE_API_KEY=your-key   # Windows PowerShell: $env:YOUTUBE_API_KEY="your-key"
   python app.py
   ```

3. Open http://localhost:5000.

## Deploy to Render

New > Blueprint > pick this repo, then enter `YOUTUBE_API_KEY`. The rest comes from `render.yaml`.

| Variable | Purpose |
| --- | --- |
| `YOUTUBE_API_KEY` | Required for video search |
| `CANVAS_HOST` | Only if your school's Canvas is not on `instructure.com` |
| `DATABASE_URL` | Postgres with pgvector. Empty means SQLite, which resets on redeploy |
| `RANKER` | Ranking method, see above |
| `HOURLY_LIMIT` | New searches per visitor per hour, default 20 |
| `RERANKER_PATH` | Folder of a fine-tuned reranker |

## Evaluate and train

Running locally, press **Label results** under any search and tick the moments that help. Candidates are shuffled so the labels don't favor a ranker.

```bash
python eval.py                 # recall@3 and MRR for every method
pip install -r requirements-train.txt
python train.py                # fine-tune the cross-encoder on your labels
python eval.py --test rerank   # score on held-out queries only
```

About 30% of queries are held out by a stable hash and never trained on.

## Security and privacy

- Only Canvas calendar URLs over HTTPS are fetched, and redirects are not followed.
- Strict Content Security Policy, cross-site POSTs refused, per-visitor search limit.
- Assignment titles and course names go to YouTube as search queries and are cached for up to 30 days.
- Labeling is off on the hosted site.

## Tests

```bash
pip install pytest && pytest -q
```

CI runs the suite on SQLite and on Postgres with pgvector. `/health` and `/stats` report uptime, p50/p95 search latency, errors and fallbacks.

## Status

Early version. No benchmark numbers yet: the labeled set is still being built, and testing against live Canvas feeds is in progress.

Not affiliated with Instructure or YouTube.
