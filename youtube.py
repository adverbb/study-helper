"""YouTube Data API search, with chapters read from video descriptions."""
import os
import re

import requests

import db

API = "https://www.googleapis.com/youtube/v3/"
TIME = re.compile(r"(?<![\d:])(?:\d{1,2}:)?\d{1,2}:\d{2}(?![\d:]|\s*[ap]\.?m\b)", re.I)  # but not 7:30 PM


LABELS = re.compile(  # "Lab 3" and "Linked Lists Lab" are labels, "Unit Circle" is a subject
    r"\b(?:homework|hw|assignment|quiz|exam|midterm|final|worksheet|problem set|discussion)\b[\s#:.-]*(?:\d+(?:\.\d+)*)?"
    r"|\b(?:lab|labs|chapter|ch|section|sec|week|module|unit)\b[\s#:.-]*(?:\d+(?:\.\d+)*|$)", re.I)
TERMS = re.compile(r"\b(?:fall|spring|summer|winter|fa|sp|su|wi)[\s-]*(?:20)?\d{2}\b|\b\d{4,}\b", re.I)


OFF_TOPIC = {"10", "20", "23"}  # YouTube categories: music, gaming, comedy


class QuotaError(ValueError):
    pass


def chapters(description):
    """Timestamps and labels, in either order, one per line."""
    out = []
    for line in description.splitlines():
        times = list(TIME.finditer(line))
        if not times:
            continue
        before, after = line[:times[0].start()], line[times[-1].end():]
        label = after if re.search(r"\w", after) else before
        label = re.sub(r"^\W*\d+[.)]\s+", "", label).strip(" \t-–—:|()[]")
        if not label:
            continue
        seconds = 0
        for part in times[0].group().split(":"):
            seconds = seconds * 60 + int(part)
        out.append({"start": seconds, "label": label})
    # A real list starts at 0:00. Allow a late start only if there are several.
    return out if out and (out[0]["start"] == 0 or len(out) >= 3) else []


def topic(title, course):
    """Search words without labels like "Lab 3" or codes like "FA2026-96814"."""
    def clean(pattern, text):
        return " ".join(pattern.sub(" ", text).split()).strip(" -:,.")
    title = re.sub(r"\b(?:fall|spring|summer|winter)\s+20\d\d\b", " ", title, flags=re.I)
    return clean(LABELS, title), clean(TERMS, course)


def _get(path, **params):
    try:
        r = requests.get(API + path, params={**params, "key": os.environ["YOUTUBE_API_KEY"]}, timeout=10)
    except requests.RequestException:  # its message contains the address, and so the API key
        raise ValueError("Could not reach YouTube. Try again in a minute.") from None
    if r.status_code in (403, 429):
        raise QuotaError("YouTube refused the request. Daily quota used up, or a bad API key.")
    if r.status_code != 200:
        raise ValueError(f"YouTube error {r.status_code}.")
    return r.json().get("items") or []


def search(query):
    """Cached, because the default quota is only about 100 searches a day."""
    cached = db.get_search(query)
    if cached is not None:
        return cached
    try:
        hits = _get("search", part="id", q=query, type="video", maxResults=25,
                    videoEmbeddable="true", relevanceLanguage="en", safeSearch="strict")
        ids = ",".join(h["id"]["videoId"] for h in hits)
        found = _get("videos", part="snippet,status", id=ids) if ids else []
        videos = [{"id": v["id"], "title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"],
                   "description": v["snippet"]["description"]}
                  for v in found
                  if not v.get("status", {}).get("madeForKids")  # YouTube has extra rules for these
                  and (v["snippet"].get("categoryId") not in OFF_TOPIC or "music" in query.lower())]
    except (KeyError, TypeError, AttributeError):
        raise ValueError("YouTube sent a reply that could not be read. Try again in a minute.") from None
    db.put_search(query, videos)
    return videos
