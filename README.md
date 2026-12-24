# Study Helper

[![test](https://github.com/adverbb/study-helper/actions/workflows/test.yml/badge.svg)](https://github.com/adverbb/study-helper/actions/workflows/test.yml)

**The right minute of the right video for each Canvas assignment.**

**[Open the live app](https://study-helper-dm0s.onrender.com)** · [Try the demo](https://study-helper-dm0s.onrender.com/demo)

<sub>Hosted on a free server, so the first visit can take about a minute to wake up.</sub>

Paste your Canvas calendar link and Study Helper lists what's due in the next 30 days. Pick an assignment and it searches YouTube, splits the results into chapters, ranks every chapter against the assignment, and starts the video there.

![Study Helper landing page](docs/landing.png)

## Features

- **Chapter-level search.** Ranks individual moments inside videos, not just whole videos, and shows the best moment from each.
- **No account.** The calendar link is saved in your browser. The server uses it to load assignments and does not store it.
- **Five ranking methods.** TF-IDF, BM25, embeddings, hybrid fusion and a cross-encoder reranker, compared with one command.
- **Asks when it isn't sure.** "Homework 5" never triggers a search. The app offers a topic from the description and waits for the student to confirm it.
- **Knows when to stay quiet.** Things you only turn in, like "Fall 2026 Activity 2" or a syllabus agreement, get no video suggestions. Music, gaming and comedy videos are skipped, and so are results that match too little of the topic.
- **Learns from votes.** Each video asks "Did this help?" Answers feed the training script and the public [stats page](https://study-helper-dm0s.onrender.com/stats).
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

## Performance

Each row compares the current code with the first version of the same step. Percentages are rounded down.

| Change | Before | After | Result |
| --- | --- | --- | --- |
| Cache repeat searches (live site) | 906 ms | 164 ms | **80% less waiting** |
| Read the query once per ranking, not once per chapter | 24 ms | 5 ms | **75%+ less time** |
| Save chapters in one transaction | 450 ms | 20 ms | **90%+ less time** |
| Consider 25 videos per search, not 8 | 8 videos | 25 videos | **3x the choices, same API quota** |

<details>
<summary>How these were measured</summary>

- **Repeat searches:** 5 topics on the live free-tier site on December 23, 2026, one new search and three repeats each, medians, timed in the browser. A small sample, so treat it as a rough figure.
- **Ranking and saving:** `python benchmark.py`, 375 generated chapters, a 150-word assignment, median of 15 runs on SQLite. Times vary by machine.
- **Not measured yet:** search quality. These numbers are about speed. Recall@3 and MRR will go here once enough real assignments are labeled.

</details>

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
| `DATABASE_URL` | Postgres with pgvector, such as Neon. Empty means SQLite, which resets on every restart, including votes and visit counts |
| `RANKER` | Ranking method, see above |
| `HOURLY_LIMIT`, `DAILY_LIMIT` | New searches per visitor, default 20 an hour and 30 a day |
| `SITE_LIMIT` | New searches a day for everyone, default 90 |
| `RERANKER_PATH` | Folder of a fine-tuned reranker |

## Evaluate and train

Running locally, press **Label results** under any search and tick the moments that help. Candidates are shuffled so the labels don't favor a ranker.

```bash
python eval.py                 # recall@3 and MRR for every method
pip install -r requirements-train.txt
python train.py                # fine-tune the cross-encoder on your labels
python eval.py --test rerank   # score on held-out queries only
```

About 30% of queries are held out by a stable hash and never trained on. Votes from the site are added to the training pairs. They only cover the three videos people were shown, so they are not used for scoring.

## Security and privacy

- Only Canvas calendar links over HTTPS are fetched. Redirects are not followed, and size and time are capped.
- Strict Content Security Policy, cross-site POSTs refused, search limits per visitor and for the whole site.
- Assignment titles and course names go to YouTube as search queries and are cached for up to 30 days. For untitled work like "Homework 5", nothing is sent until the student confirms a topic.
- Full details: [privacy and terms](https://study-helper-dm0s.onrender.com/privacy).
- Visits are counted with a random browser ID, stored hashed and unlinked after 90 days. Visitors can opt out, and Global Privacy Control is respected.
- Labeling is off on the hosted site.

## Tests

```bash
pip install pytest && pytest -q
```

CI runs the suite on SQLite and on Postgres with pgvector. `/health` reports uptime, `/metrics` reports p50/p95 search latency, errors and fallbacks, and `/stats` is the public usage page.

## Status

Early version. No search-quality numbers yet: the labeled set is still being built, and testing against live Canvas feeds is in progress.

Not affiliated with Instructure or YouTube.
