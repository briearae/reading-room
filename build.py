#!/usr/bin/env python3
"""Fetch Reading Room feeds and render the static site.

Reads sources.json, writes cache.json, and renders site/index.html.
Paths are relative to this file (the repository root).

Usage:
  python3 build.py [--days 14] [--max 5] [--skip-fetch]
"""
import html
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
WEB = ROOT / "web"
DAYS = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 14
MAXN = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 5
SKIP = "--skip-fetch" in sys.argv
UA = "Mozilla/5.0 (X11; Linux x86_64) Chrome/120 ReadingRoom/1.0"
NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
    "content": "http://purl.org/rss/1.0/modules/content/",
}
MT = ZoneInfo("America/Denver")
PREFERRED_YOUTUBE = [
    "The Confessionals",
    "Cal Newport",
    "Lady of the Library",
    "Socrates in the City",
    "The Second Story",
    "Paul Kingsnorth",
]


def get(url):
    last = None
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            return urllib.request.urlopen(req, timeout=30).read()
        except Exception as exc:
            last = exc
            time.sleep(1.5)
    raise last


def clean(text, limit=320):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",.;:- ") + "…"
    return text


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def fmt_date(iso):
    dt = datetime.fromisoformat(iso).astimezone(MT)
    return dt.strftime("%b %-d, %Y")


def yt_items(src, raw):
    root = ET.fromstring(raw)
    out = []
    for entry in root.findall("a:entry", NS):
        vid = entry.findtext("yt:videoId", namespaces=NS)
        published = entry.findtext("a:published", namespaces=NS)
        link = entry.find("a:link", NS)
        out.append({
            "source": src["title"],
            "source_key": src["key"],
            "type": "youtube",
            "title": (entry.findtext("a:title", namespaces=NS) or "").strip(),
            "date": published,
            "url": link.get("href") if link is not None else "https://www.youtube.com/watch?v=" + vid,
            "thumbnail": "https://i.ytimg.com/vi/%s/hqdefault.jpg" % vid,
            "excerpt": clean(entry.findtext("media:group/media:description", namespaces=NS)),
            "video_id": vid,
        })
    return out


def sub_items(src, raw):
    root = ET.fromstring(raw)
    out = []
    for item in root.iter("item"):
        full = item.findtext("content:encoded", namespaces=NS) or ""
        desc = item.findtext("description") or ""
        published = parsedate_to_datetime(item.findtext("pubDate")).astimezone(timezone.utc)
        out.append({
            "source": src["title"],
            "source_key": src["key"],
            "type": "substack",
            "title": (item.findtext("title") or "").strip(),
            "date": published.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "url": (item.findtext("link") or "").strip(),
            "thumbnail": None,
            "excerpt": clean(desc or full),
            "video_id": None,
        })
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Turn redirects into HTTPError responses so the status and Location can be read."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT = urllib.request.build_opener(_NoRedirect)


def probe_short(video_id):
    """Ask YouTube whether /shorts/<id> is a Short.

    YouTube serves https://www.youtube.com/shorts/<id> directly (HTTP 200) when the
    video is a Short, and redirects (HTTP 303) to /watch?v=<id> when it is a regular
    video. Returns True (Short), False (regular video) or None (couldn't tell).
    """
    req = urllib.request.Request(
        "https://www.youtube.com/shorts/" + video_id,
        headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
        method="HEAD",
    )
    try:
        resp = _NO_REDIRECT.open(req, timeout=15)
        code = resp.status
        location = resp.headers.get("Location") or ""
        resp.close()
    except urllib.error.HTTPError as exc:
        code = exc.code
        location = (exc.headers.get("Location") if exc.headers else "") or ""
    except Exception:
        return None
    if code == 200:
        return True
    if code in (301, 302, 303, 307, 308) and "/watch" in location:
        return False
    return None


def classify_shorts(items, known):
    """Fill `known` (video id -> True/False) for YouTube items not yet classified.

    A link containing /shorts/ is a Short without any request. Definitive probe
    results are cached in `known`; unknown results are not cached, so they are
    retried on the next run and the video is kept in the meantime.
    """
    todo = []
    for item in items:
        vid = item.get("video_id")
        if item.get("type") != "youtube" or not vid:
            continue
        if "/shorts/" in (item.get("url") or ""):
            known[vid] = True
        elif vid not in known and vid not in todo:
            todo.append(vid)
    if not todo:
        return
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(8) as pool:
        for vid, result in zip(todo, pool.map(probe_short, todo)):
            if result is not None:
                known[vid] = result
    unknown = [vid for vid in todo if vid not in known]
    if unknown:
        print("  shorts check inconclusive for %d video(s); keeping them" % len(unknown))


def is_short(item, known):
    if item.get("type") != "youtube" or not item.get("video_id"):
        return False
    if "/shorts/" in (item.get("url") or ""):
        return True
    return known.get(item["video_id"]) is True


def drop_shorts(items, known):
    return [item for item in items if not is_short(item, known)]


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def fetch(sources):
    old_cache = load_json(ROOT / "cache.json", {})
    old = old_cache.get("sources", {})
    shorts = old_cache.get("shorts")
    if not isinstance(shorts, dict):
        shorts = {}
    srcs = []
    for entry in sources.get("youtube", []):
        srcs.append({
            **entry,
            "key": "yt:" + entry["handle"],
            "kind": "youtube",
            "title": entry.get("title") or "@" + entry["handle"],
        })
    for entry in sources.get("substack", []):
        srcs.append({**entry, "key": "ss:" + entry["name"], "kind": "substack"})

    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS)

    def within(items):
        kept = []
        for item in items:
            try:
                if datetime.fromisoformat(item["date"]) >= cutoff:
                    kept.append(item)
            except Exception:
                continue
        return kept

    def work(src):
        if not src.get("feed_url") or src.get("status") == "unresolved":
            return src["key"], {"status": "unresolved", "error": src.get("note") or "no feed url"}
        try:
            raw = get(src["feed_url"])
            items = (yt_items if src["kind"] == "youtube" else sub_items)(src, raw)
            items = within(items)
            items.sort(key=lambda item: item["date"], reverse=True)
            return src["key"], {
                "status": "ok",
                # YouTube: keep every in-window upload for now; Shorts are removed
                # and the list is trimmed to MAXN after the Shorts check below.
                "items": items if src["kind"] == "youtube" else items[:MAXN],
                "last_ok": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "error": None,
            }
        except Exception as exc:
            return src["key"], {"status": "failed", "error": "%s: %s" % (type(exc).__name__, exc)}

    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(6) as pool:
        res = dict(pool.map(work, srcs))

    # Classify YouTube uploads (including previously cached ones) as Shorts or not.
    yt_candidates = []
    for src in srcs:
        if src["kind"] != "youtube":
            continue
        yt_candidates.extend(res[src["key"]].get("items") or [])
        yt_candidates.extend(old.get(src["key"], {}).get("items") or [])
    classify_shorts(yt_candidates, shorts)
    shorts_removed = 0

    new = {}
    for src in srcs:
        key = src["key"]
        result = res[key]
        prev = old.get(key, {})
        if result["status"] == "failed":
            result = {
                **result,
                "items": within(prev.get("items", [])),
                "last_ok": prev.get("last_ok"),
                "stale": True,
            }
        result.setdefault("items", [])
        if src["kind"] == "youtube":
            kept = drop_shorts(result["items"], shorts)
            shorts_removed += len(result["items"]) - len(kept)
            result["items"] = kept
        result["items"] = result["items"][:MAXN]
        result.update(title=src["title"], kind=src["kind"], handle=src.get("handle") or src.get("name"))
        new[key] = result

    now = datetime.now(timezone.utc)
    cache = {
        "refreshed_at": now.isoformat(timespec="seconds"),
        "refreshed_at_mt": now.astimezone(MT).strftime("%b %-d, %Y, %-I:%M %p %Z"),
        "days": DAYS,
        "max_per_source": MAXN,
        "shorts": dict(sorted(
            (vid, flag) for vid, flag in shorts.items()
            if vid in {item.get("video_id") for item in yt_candidates}
        )),
        "sources": new,
    }
    (ROOT / "cache.json").write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n")
    total = sum(len(value["items"]) for value in new.values())
    print("refreshed", cache["refreshed_at_mt"], "| items:", total)
    print("  shorts removed:", shorts_removed)
    for key, value in new.items():
        if value["status"] not in ("ok", "link_only"):
            print("  PROBLEM", key, value["status"], (value.get("error") or "")[:160])
    quiet = [value["handle"] for value in new.values() if value["status"] == "ok" and not value["items"]]
    print("  no recent items:", quiet)
    return cache


def plural(n, singular, plural_form=None):
    plural_form = plural_form or singular + "s"
    return "%d %s" % (n, singular if n == 1 else plural_form)


def hero_counts(sources):
    youtube = [s for s in sources.get("youtube", []) if s.get("status") == "resolved"]
    substack = [s for s in sources.get("substack", []) if s.get("status") == "resolved"]
    socials = sources.get("socials", [])
    x_accounts = [s for s in socials if s.get("platform") == "x"]
    instagram = [s for s in socials if s.get("platform") == "instagram"]
    parts = [
        plural(len(youtube), "YouTube channel"),
        plural(len(substack), "Substack"),
        plural(len(x_accounts), "X account"),
        plural(len(instagram), "Instagram profile"),
    ]
    return "Following " + " · ".join(parts)


def youtube_footer(sources):
    resolved = [s for s in sources.get("youtube", []) if s.get("status") == "resolved" and s.get("title")]
    titles = [s["title"] for s in resolved]
    shown = [name for name in PREFERRED_YOUTUBE if name in titles]
    rest = [title for title in titles if title not in shown]
    if len(shown) < 6:
        shown.extend(rest[: 6 - len(shown)])
    shown_set = set(shown)
    remaining = [s for s in resolved if s["title"] not in shown_set]
    text = ", ".join(shown)
    if remaining:
        text += " and %d more" % len(remaining)
    return text


def rule(centered=False, section=False):
    cls = "rule"
    if centered:
        cls += " center"
    if section:
        cls += " section-rule"
    stub = '<span class="stub"></span>' if section else "<span></span>"
    return '<div class="%s" aria-hidden="true">%s<i class="diamond"></i><span></span></div>' % (cls, stub)


def external(href, label):
    return (
        '<a class="out-link" href="%s" target="_blank" rel="noopener noreferrer">%s'
        '<span class="sr-only"> (opens in a new tab)</span></a>'
    ) % (esc(href), esc(label))


def video_card(item, featured=False):
    kicker = item["source"]
    if featured:
        kicker = "Featured · " + item["source"]
    title = item["title"] or "Untitled video"
    vid = item.get("video_id") or ""
    loading = "eager" if featured else "lazy"
    anchor = "" if featured else ' id="v-%s"' % esc(vid)
    button = ""
    if vid:
        button = (
            '<button type="button" class="play" data-video-id="%s" data-title="%s" '
            'aria-label="%s"><img src="%s" alt="" loading="%s" decoding="async">'
            '<span class="play-icon" aria-hidden="true"></span></button>'
        ) % (esc(vid), esc(title), esc("Play " + title), esc(item.get("thumbnail") or ""), loading)
    else:
        button = '<img src="%s" alt="" loading="%s" decoding="async">' % (esc(item.get("thumbnail") or ""), loading)
    link = external(item.get("url") or "https://www.youtube.com/", "Watch on YouTube →")
    cls = "video-card featured" if featured else "video-card"
    footer = link
    if not featured:
        anchor += ' data-video-id="%s"' % esc(vid)
        if vid:
            footer = (
                '<div class="card-foot">%s'
                '<button type="button" class="hide-video" data-hide-video="%s" aria-label="%s">Hide</button>'
                '</div>'
            ) % (link, esc(vid), esc("Hide " + title))
    return (
        '<article class="%s"%s>'
        '<div class="thumb">%s</div>'
        '<div class="card-body"><p class="kicker">%s</p><h3>%s</h3>'
        '<p class="when">%s</p>%s</div></article>'
    ) % (cls, anchor, button, esc(kicker), esc(title), esc(fmt_date(item["date"])), footer)


def essay_card(item, anchor):
    return (
        '<article class="essay" id="%s">'
        '<div class="essay-top"><p class="kicker">%s</p><p class="when">%s</p></div>'
        "<h3>%s</h3>%s%s</article>"
    ) % (
        esc(anchor),
        esc(item["source"]),
        esc(fmt_date(item["date"])),
        esc(item["title"] or "Untitled"),
        ('<p class="excerpt">%s</p>' % esc(item["excerpt"])) if item.get("excerpt") else "",
        external(item.get("url") or "#", "Read on Substack →"),
    )


def feed_row(item, href, kind):
    return (
        '<a class="feed-row" href="%s"><span class="badge">%s</span>'
        '<span><span class="feed-title">%s</span>'
        '<span class="feed-meta">%s · %s</span></span>'
        '<span class="arrow" aria-hidden="true">→</span></a>'
    ) % (esc(href), esc(kind), esc(item["title"] or "Untitled"), esc(item["source"]), esc(fmt_date(item["date"])))


def social_card(entry):
    platform = entry.get("platform")
    if platform == "instagram":
        kicker, label = "Instagram · Profile", "Open on Instagram →"
    else:
        kicker, label = "X · Profile", "View on X →"
    blurb = entry.get("blurb") or "This card links to the profile."
    return (
        '<article class="social-card"><p class="kicker">%s</p><h3>%s</h3>'
        '<p class="handle">@%s</p><hr class="hairline">'
        '<p class="social-note">%s</p><p class="when">Profile link only</p>%s</article>'
    ) % (esc(kicker), esc(entry.get("title") or entry.get("handle")), esc(entry.get("handle")), esc(blurb), external(entry.get("profile_url") or "#", label))


NOTEBOOK_HTML = """<div class="notebook" id="notebook-app">
        <noscript><p class="empty notebook-noscript">The notebook needs JavaScript to save your writing in this browser.</p></noscript>
        <aside class="nb-index" aria-label="Notebook entries">
          <div class="nb-index-head">
            <p class="kicker">Entries</p>
            <button type="button" class="nb-link nb-new" id="nb-new">+ New entry</button>
          </div>
          <ol class="nb-list" id="nb-list"></ol>
        </aside>
        <div class="nb-page">
          <div class="nb-page-head">
            <label class="sr-only" for="nb-title">Entry title</label>
            <input class="nb-title" id="nb-title" type="text" maxlength="160" autocomplete="off" spellcheck="true" placeholder="Untitled entry">
            <p class="nb-date" id="nb-date"></p>
          </div>
          <label class="sr-only" for="nb-text">Notebook page</label>
          <textarea class="nb-text" id="nb-text" rows="14" spellcheck="true" placeholder="Begin writing\u2026"></textarea>
          <div class="nb-foot">
            <p class="nb-status" id="nb-status" aria-live="polite">Saved locally in this browser.</p>
            <div class="nb-tools">
              <button type="button" class="nb-link" id="nb-copy">Copy</button>
              <button type="button" class="nb-link" id="nb-download">Download .md</button>
              <button type="button" class="nb-link nb-delete" id="nb-delete">Delete entry</button>
            </div>
          </div>
        </div>
      </div>"""


def section_head(eyebrow, title, description, title_id):
    return (
        '<header class="section-head"><p class="eyebrow">%s</p><h2 id="%s">%s</h2>%s'
        '<p class="lede">%s</p></header>'
    ) % (esc(eyebrow), esc(title_id), esc(title), rule(section=True), esc(description))


def render(sources, cache):
    videos = []
    essays = []
    shorts = cache.get("shorts") if isinstance(cache.get("shorts"), dict) else {}
    for value in cache.get("sources", {}).values():
        for item in value.get("items") or []:
            if item.get("type") == "youtube" and item.get("video_id"):
                if not is_short(item, shorts):
                    videos.append(item)
            elif item.get("type") == "substack" and item.get("url"):
                essays.append(item)
    videos.sort(key=lambda item: item["date"], reverse=True)
    essays.sort(key=lambda item: item["date"], reverse=True)
    featured = videos[0] if videos else None
    featured_id = featured.get("video_id") if featured else None

    mixed = []
    for item in videos:
        if item.get("video_id") == featured_id:
            continue
        mixed.append((item, "#v-" + item["video_id"], "Video"))
    for index, item in enumerate(essays, start=1):
        mixed.append((item, "#e-%d" % index, "Essay"))
    mixed.sort(key=lambda row: row[0]["date"], reverse=True)
    mixed = mixed[:5]

    essay_html = []
    for index, item in enumerate(essays, start=1):
        essay_html.append(essay_card(item, "e-%d" % index))

    video_html = [video_card(item) for item in videos]
    social_html = [social_card(entry) for entry in sources.get("socials", []) if entry.get("profile_url")]

    new_parts = []
    if featured:
        new_parts.append(video_card(featured, featured=True))
    else:
        new_parts.append('<p class="empty">No new videos to feature in the last %d days.</p>' % DAYS)
    if mixed:
        new_parts.append('<div class="feed-list">' + "".join(feed_row(*row) for row in mixed) + "</div>")
    elif not essays and not videos:
        new_parts.append('<p class="empty">Nothing new in the last %d days.</p>' % DAYS)

    youtube_body = (
        '<div class="cards videos" data-rows="3">' + "".join(video_html) + "</div>"
        '<p class="yt-status" id="yt-status" aria-live="polite"></p>'
        if video_html
        else '<p class="empty">No new videos in the last %d days.</p>' % DAYS
    )
    substack_body = (
        '<div class="cards essays">' + "".join(essay_html) + "</div>"
        if essay_html
        else '<p class="empty">No new essays in the last %d days.</p>' % DAYS
    )
    social_body = '<div class="cards socials">' + "".join(social_html) + "</div>"

    substack_names = ", ".join(
        s.get("title") or s.get("name")
        for s in sources.get("substack", [])
        if s.get("status") == "resolved"
    )
    x_handles = ", ".join(
        "@" + s["handle"] for s in sources.get("socials", []) if s.get("platform") == "x"
    )
    ig_handles = ", ".join(
        "@" + s["handle"] + " (profile link only)"
        for s in sources.get("socials", [])
        if s.get("platform") == "instagram"
    )
    unresolved = [
        "@" + s["handle"]
        for s in sources.get("youtube", [])
        if s.get("status") == "unresolved"
    ]
    stale = any(v.get("stale") for v in cache.get("sources", {}).values())
    note = "Gathered from public feeds · Last gathered " + cache.get("refreshed_at_mt", "")
    if unresolved:
        note += " · Unresolved: " + ", ".join(unresolved)
    if stale:
        note += " · Some sources could not be reached and are showing the last good items"

    page = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="A quiet corner for the things worth watching and reading, gathered from the channels, letters and voices Brianna follows.">
<meta name="theme-color" content="#1c120c">
<title>Brianna's Reading Room</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@500;600&amp;family=EB+Garamond:ital,wght@0,400;0,500;1,400;1,500&amp;display=swap" rel="stylesheet">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Crect width='16' height='16' fill='%231c120c'/%3E%3Crect x='5' y='5' width='6' height='6' transform='rotate(45 8 8)' fill='%23c9a961'/%3E%3C/svg%3E">
<link rel="stylesheet" href="styles.css">
<script>document.documentElement.classList.add("js")</script>
</head>
<body>
<a class="skip" href="#content">Skip to content</a>
<header class="site-header">
  <div class="wrap nav">
    <a class="wordmark" href="#top">Brianna's Reading Room</a>
    <button class="menu-toggle" type="button" aria-expanded="false" aria-controls="nav-links">
      <span class="sr-only">Menu</span>
      <span aria-hidden="true"></span>
    </button>
    <nav id="nav-links" class="nav-links" aria-label="Sections">
      <a href="#new">New This Week</a>
      <a href="#youtube">YouTube</a>
      <a href="#substack">Substack</a>
      <a href="#socials">Socials</a>
      <a href="#notebook">Notebook</a>
    </nav>
  </div>
</header>
<main id="content">
  <section class="hero" id="top" aria-labelledby="site-title">
    <div class="wrap">
      <div class="hero-plate">
        <p class="eyebrow">A reading room · open to visitors</p>
        <h1 id="site-title">Brianna's Reading Room</h1>
        __HERO_RULE__
        <p class="intro">A quiet corner for the things worth watching and reading, gathered from the channels, letters and voices I follow, so I can enjoy them without wandering the noisy corners of the internet.</p>
        <p class="counts">__COUNTS__</p>
      </div>
    </div>
  </section>
  <section class="band band-walnut" id="new" aria-labelledby="new-title">
    <div class="wrap">
      __NEW_HEAD__
      <div class="new-layout">__NEW_BODY__</div>
    </div>
  </section>
  <section class="band band-dark" id="youtube" aria-labelledby="youtube-title">
    <div class="wrap">
      __YT_HEAD__
      __YT_BODY__
    </div>
  </section>
  <section class="band band-oxblood" id="substack" aria-labelledby="substack-title">
    <div class="wrap">
      __SS_HEAD__
      __SS_BODY__
    </div>
  </section>
  <section class="band band-walnut" id="socials" aria-labelledby="socials-title">
    <div class="wrap">
      __SO_HEAD__
      __SO_BODY__
    </div>
  </section>
  <section class="band band-dark" id="notebook" aria-labelledby="notebook-title">
    <div class="wrap">
      __NB_HEAD__
      __NB_BODY__
    </div>
  </section>
</main>
<footer class="site-footer">
  <div class="wrap">
    <div class="footer-cols">
      <div>
        <p class="footer-wordmark">Brianna's Reading Room</p>
        <p class="blurb">A quiet corner of the internet for watching and reading without the noise. Everything here is gathered from public feeds and refreshed on a schedule.</p>
      </div>
      <nav aria-label="Footer">
        <h2>Sections</h2>
        <ul>
          <li><a href="#new">New This Week</a></li>
          <li><a href="#youtube">YouTube</a></li>
          <li><a href="#substack">Substack</a></li>
          <li><a href="#socials">Socials</a></li>
          <li><a href="#notebook">Notebook</a></li>
        </ul>
      </nav>
      <div class="sources">
        <h2>Sources</h2>
        <p>YouTube: __YT_FOOTER__</p>
        <p>Substack: __SS_FOOTER__</p>
        <p>X: __X_FOOTER__</p>
        <p>Instagram: __IG_FOOTER__</p>
      </div>
    </div>
    __FOOT_RULE__
    <p class="colophon">__NOTE__</p>
  </div>
</footer>
<script src="main.js"></script>
</body>
</html>
"""
    replacements = {
        "__HERO_RULE__": rule(centered=True),
        "__COUNTS__": esc(hero_counts(sources)),
        "__NEW_HEAD__": section_head(
            "I · Fresh from the shelves",
            "New This Week",
            "A mixed stream of the latest videos, essays and posts from everything I follow.",
            "new-title",
        ),
        "__NEW_BODY__": "".join(new_parts),
        "__YT_HEAD__": section_head(
            "II · The viewing room",
            "YouTube",
            "New videos from the channels I return to, ready to watch right here.",
            "youtube-title",
        ),
        "__YT_BODY__": youtube_body,
        "__SS_HEAD__": section_head(
            "III · The reading desk",
            "Substack",
            "Essays and letters from the writers I follow, with a taste of each before you click through.",
            "substack-title",
        ),
        "__SS_BODY__": substack_body,
        "__SO_HEAD__": section_head(
            "IV · The correspondence",
            "Socials",
            "Short notes from X and Instagram, gathered in one quiet place.",
            "socials-title",
        ),
        "__SO_BODY__": social_body,
        "__NB_HEAD__": section_head(
            "V · The writing desk",
            "Notebook",
            "An open notebook for thoughts, quotes and notes while you watch and read. It saves itself as you write.",
            "notebook-title",
        ),
        "__NB_BODY__": NOTEBOOK_HTML,
        "__YT_FOOTER__": esc(youtube_footer(sources)),
        "__SS_FOOTER__": esc(substack_names),
        "__X_FOOTER__": esc(x_handles),
        "__IG_FOOTER__": esc(ig_handles),
        "__FOOT_RULE__": rule(centered=False),
        "__NOTE__": esc(note),
    }
    for key, value in replacements.items():
        page = page.replace(key, value)
    SITE.mkdir(parents=True, exist_ok=True)
    shutil.copy(WEB / "styles.css", SITE / "styles.css")
    shutil.copy(WEB / "main.js", SITE / "main.js")
    (SITE / "index.html").write_text(page)
    print("wrote", SITE / "index.html")
    print(" ", hero_counts(sources))
    print("  videos", len(videos), "essays", len(essays), "socials", len(social_html))


def main():
    sources = json.loads((ROOT / "sources.json").read_text())
    if SKIP:
        cache = load_json(ROOT / "cache.json", {})
        if not cache:
            sys.exit("cache.json is missing; run without --skip-fetch")
    else:
        cache = fetch(sources)
    render(sources, cache)


if __name__ == "__main__":
    main()
