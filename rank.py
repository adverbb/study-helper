"""Retrieval methods, simplest first. eval.py compares them."""
import math
import os
import re
import unicodedata
from collections import Counter
from functools import lru_cache

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from youtube import chapters

STOP = set("""a about after all also an and any are as at be been before but by can do each for from get has have
how i if in into is it its may more must my no not of on one or our out part please should so submit than that the
their them then there these they this to up us use using was we what when which will with you your""".split())
METHODS = ("keyword", "bm25", "embed", "hybrid", "rerank")


@lru_cache(maxsize=1)
def _embedder():
    from fastembed import TextEmbedding
    return TextEmbedding("BAAI/bge-small-en-v1.5")


@lru_cache(maxsize=2)
def _cross_encoder(path):
    """Returns score(query, texts). A path means your fine-tuned model."""
    if path:
        from sentence_transformers import CrossEncoder
        model = CrossEncoder(path)
        return lambda q, texts: model.predict([(q, t) for t in texts])
    from fastembed.rerank.cross_encoder import TextCrossEncoder
    model = TextCrossEncoder("Xenova/ms-marco-MiniLM-L-6-v2")
    return lambda q, texts: list(model.rerank(q, texts))


def embed(texts):
    return np.array(list(_embedder().embed(texts)))  # unit length


def moments(videos):
    """One candidate per chapter; a video without chapters is one candidate at 0:00."""
    out = []
    for v in videos:
        for c in chapters(v["description"]) or [{"start": 0, "label": ""}]:
            out.append({"video": v["id"], "title": v["title"], "channel": v["channel"],
                        "start": c["start"], "label": c["label"],
                        "text": f'{v["title"]}. {c["label"]}'})
    return out


def _stem(word):
    """Light stemming, so insert, inserting and insertion all match."""
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        word = word[:-1]
    for ending in ("ing", "ion", "ed"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[:-len(ending)]
            if word[-1] == word[-2] and word[-1] not in "lsz":  # running -> run
                word = word[:-1]
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def _words(text):
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9+#]+", plain)
    return [_stem(w) for w in words if w not in STOP] or words


def bm25(query, texts, k1=1.5, b=0.75):
    docs = [Counter(_words(t)) for t in texts]
    average = sum(sum(d.values()) for d in docs) / len(docs) or 1
    df = Counter(w for d in docs for w in d)
    terms = set(_words(query))  # once, not once per chapter
    scores = []
    for d in docs:
        length = sum(d.values())
        scores.append(sum(
            math.log(1 + (len(docs) - df[w] + 0.5) / (df[w] + 0.5))
            * d[w] * (k1 + 1) / (d[w] + k1 * (1 - b + b * length / average))
            for w in terms if w in d))
    return np.array(scores)


def _order(scores):
    return sorted(range(len(scores)), key=lambda i: -scores[i])


def fuse(*orders, k=60):
    """Reciprocal rank fusion: combines rankings without mixing raw score scales."""
    total = Counter()
    for order in orders:
        for position, i in enumerate(order):
            total[i] += 1 / (k + position + 1)
    return [i for i, _ in total.most_common()]


def rank(query, texts, method):
    """Indices of texts, best first."""
    if method == "keyword":
        m = TfidfVectorizer(analyzer=_words).fit_transform([query] + texts)
        return _order(cosine_similarity(m[0], m[1:])[0])
    if method == "bm25":
        return _order(bm25(query, texts))
    if method not in ("embed", "hybrid", "rerank"):
        raise ValueError(f"unknown method {method}")
    vectors = embed([query] + texts)
    semantic = _order(vectors[1:] @ vectors[0])
    if method == "embed":
        return semantic
    both = fuse(_order(bm25(query, texts)), semantic)
    if method == "hybrid":
        return both
    head, tail = both[:20], both[20:]
    scores = _cross_encoder(os.getenv("RERANKER_PATH", ""))(query, [texts[i] for i in head])
    return [head[i] for i in _order(scores)] + tail


def top(query, candidates, method, k=3, per_video=1):
    """Best k moments, with at most per_video from any one video."""
    if not candidates:
        return []
    out, used = [], Counter()
    for i in rank(query, [c["text"] for c in candidates], method):
        c = candidates[i]
        if used[c["video"]] < per_video:
            used[c["video"]] += 1
            out.append(c)
        if len(out) == k:
            break
    return out
