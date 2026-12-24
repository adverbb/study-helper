"""YouTube Data API search, with chapters read from video descriptions."""
import os
import re

import requests

import db

API = "https://www.googleapis.com/youtube/v3/"
STAMP = re.compile(r"^\W*((?:\d{1,2}:)?\d{1,2}:\d{2})\W+(.+?)\s*$", re.M)


LABELS = re.compile(r"\b(?:lab|labs|homework|hw|assignment|quiz|exam|midterm|final|worksheet|problem set|discussion|"
                    r"chapter|ch|section|sec|week|module|unit)\b[\s#:.-]*(?:\d+(?:\.\d+)*)?", re.I)
TERMS = re.compile(r"\b(?:fall|spring|summer|winter|fa|sp|su|wi)[\s-]*(?:20)?\d{2}\b|\b\d{4,}\b", re.I)


class QuotaError(ValueError):
    pass


def chapters(description):
    out = []
    for stamp, label in STAMP.findall(description):
        seconds = 0
        for part in stamp.split(":"):
            seconds = seconds * 60 + int(part)
        out.append({"start": seconds, "label": label})
    return out


def topic(title, course):
    """Search words without labels like "Lab 3" or codes like "FA2026-96814"."""
    def clean(pattern, text):
        return " ".join(pattern.sub(" ", text).split()).strip(" -:,.")
    return clean(LABELS, title), clean(TERMS, course)


def _get(path, **params):
    r = requests.get(API + path, params={**params, "key": os.environ["YOUTUBE_API_KEY"]}, timeout=15)
    if r.status_code in (403, 429):
        raise QuotaError("YouTube refused the request. Daily quota used up, or a bad API key.")
    if r.status_code != 200:
        raise ValueError(f"YouTube error {r.status_code}.")
    return r.json()["items"]


def search(query):
    """Cached, because the default quota is only about 100 searches a day."""
    cached = db.get_search(query)
    if cached is not None:
        return cached
    hits = _get("search", part="id", q=query, type="video", maxResults=25,
                videoEmbeddable="true", relevanceLanguage="en", safeSearch="strict")
    ids = ",".join(h["id"]["videoId"] for h in hits)
    found = _get("videos", part="snippet,status", id=ids) if ids else []
    videos = [{"id": v["id"], "title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"],
               "description": v["snippet"]["description"]}
              for v in found if not v.get("status", {}).get("madeForKids")]  # YouTube has extra rules for these
    db.put_search(query, videos)
    return videos
