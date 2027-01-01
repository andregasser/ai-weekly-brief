"""Time windows, local carry-over and primary links for editorial discovery."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import html
import json
import re
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

try:
    from . import curation
    from .evidence_cache import host
except ImportError:
    import curation
    from evidence_cache import host


PROJECT_SOURCES = {"Product Hunt", "GitHub Trending", "TLDR AI", "The Rundown AI",
                   "Hacker News AI 100+ points", "Simon Willison"}
PROJECT_SIGNALS = {"tool", "coding", "workflow", "experiment"}
RUNNABLE = re.compile(r"\b(?:run|runs|install|download|local|offline|self.hosted|docker|gguf|cli|demo|"
                      r"lokal\w*|ausführen|installier\w*)\b", re.I)
MIN_DIRECT = 8


def instant(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError, ValueError):
        return None


def as_of(run_date):
    # A historical replay must not use a future day's feeds.
    end = datetime.combine(date.fromisoformat(run_date), datetime.max.time(), ZoneInfo("Europe/Zurich"))
    return min(datetime.now(timezone.utc), end.astimezone(timezone.utc))


def weekly_start(now):
    # Keep the same Zurich wall-clock hour across DST changes. Include a small
    # overlap so differences in timer jitter cannot leave a gap between issues.
    local = now.astimezone(ZoneInfo("Europe/Zurich"))
    return (local.replace(minute=0, second=0, microsecond=0) - timedelta(days=7)).astimezone(timezone.utc)


def bounds(now, previous):
    base = now - timedelta(hours=24)
    last = instant(previous)
    start = min(base, last) if last else now - timedelta(hours=48)
    return start, min(start, now - timedelta(hours=72))


def google_link(url, description, publisher):
    """Only use an exposed article URL on the RSS publisher's own domain."""
    if host(url) != "news.google.com":
        return url
    domain = host(publisher).removeprefix("www.")
    if not domain or domain == "google.com" or domain.endswith(".google.com"):
        return url
    query = parse_qs(urlsplit(url).query)
    links = query.get("url", []) + query.get("q", [])
    links += re.findall(r"""href\s*=\s*["'](https?://[^'"]+)["']""", html.unescape(description), re.I)
    for link in links:
        name = host(link)
        if name != domain and not name.endswith("." + domain):
            continue
        parts = urlsplit(link)
        if (parts.scheme in ("http", "https") and not parts.username and not parts.password
                and parts.path.strip("/") and not parts.path.startswith("/rss/")):
            return link
    return url


def originals(items):
    """Prefer a direct feed item over a Google News copy with the same headline."""
    def title(text):
        return " ".join(text.casefold().split())
    direct = {title(i["title"]): i for i in items if host(i["url"]) != "news.google.com"}
    for item in items:
        if host(item["url"]) != "news.google.com":
            continue
        key = title(item["title"].rsplit(" - ", 1)[0])
        match = direct.get(key)
        if match and len(key) >= 30 and (not item.get("publisher_url") or
                host(match["url"]).removeprefix("www.") == host(item["publisher_url"]).removeprefix("www.")):
            item.update(google_url=item["url"], url=match["url"])


def archived(output, run_date, *, weekly=False):
    """Read at most one snapshot per day. Never inherit a previous run's decisions."""
    if output.parent.parent.name != run_date or not output.parent.name.startswith("run."):
        return
    for age in range(1, 15):
        day = (date.fromisoformat(run_date) - timedelta(days=age)).isoformat()
        folder = output.parent.parent.parent / day
        # Earlier snapshots still provide leads during the first two weeks.
        files = [path for name in (".ai-weekly", ".ai-daily")
                 for path in folder.glob(f"run.*/{name}/feed-items.json")]
        for path in sorted(files, key=lambda p: p.stat().st_mtime_ns, reverse=True):
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                if saved["run_date"] != day:
                    continue
                if not isinstance(saved.get("items"), list):
                    continue
                for row in saved["items"]:
                    if not isinstance(row, dict) or not all(row.get(k) for k in ("url", "source", "title")):
                        continue
                    if row.get("archived_on") or (not weekly and not instant(row.get("published_at"))):
                        continue
                    yield dict(row, archived_on=day)
                break
            except (KeyError, TypeError, ValueError, OSError, AttributeError):
                continue


def collect(feeds, history, now, previous, limits, past=(), *, weekly=False):
    if weekly:
        start = floor = weekly_start(now)
    else:
        start, floor = bounds(now, previous)
    earliest = now - timedelta(days=14)
    live = [dict(i) for feed in feeds for i in feed["items"]]
    originals(live)
    seen = {i["url"] for i in live}
    current, reserve, projects = [], [], []
    excluded = Counter()
    index = curation.coverage_index(history)
    snapshots = set()
    for item in live + list(past):
        saved = item.get("archived_on")
        if saved:
            snapshots.add(saved)
            if item["url"] in seen:
                continue
            seen.add(item["url"])
        stamp = instant(item.get("published_at"))
        if item.get("benchmark_kind") and item.get("published_at") and len(item["published_at"]) == 10:
            # Date-only listings may straddle the lower bound. They never prove release timing.
            if item["published_at"] > now.date().isoformat():
                continue
            stamp = min(datetime.fromisoformat(item["published_at"]).replace(
                hour=23, minute=59, second=59, tzinfo=timezone.utc), now)
        if stamp and stamp > now:
            excluded["future"] += 1
            continue
        # Archived articles in the weekly window compete on the same terms as
        # live leads. A snapshot date never substitutes for a publication date.
        if weekly and saved and not stamp and saved < start.date().isoformat():
            excluded["age"] += 1
            continue
        if (weekly or not saved) and (not stamp or stamp >= start):
            current.append(item)
            continue
        if not stamp or stamp < min(earliest, floor):
            excluded["age"] += 1
            continue
        if curation.prior_coverage(item, index):
            excluded["covered"] += 1
            continue
        signal = curation.signals(item)
        trace = {}
        points = curation.score(item, signal=signal, trace=trace)
        if trace.get("limited_scope") or signal in {"maintenance", "announcement"}:
            excluded["routine"] += 1
            continue
        score = sum(points.values())
        if stamp >= start:
            current.append(dict(item, pool="news"))
        elif stamp >= floor:
            reserve.append((score, stamp, item))
        elif (score >= 40 and stamp >= earliest and
              (signal in PROJECT_SIGNALS or (signal == "local model" and RUNNABLE.search(item["title"])))):
            projects.append((score, stamp, item))
        else:
            excluded["no_project"] += 1

    initial, _ = curation.shortlist(current, history, limits["max_candidates"], limits["max_per_source"])
    direct = sum(host(i["url"]) != "news.google.com" and not i.get("low_priority") for i in initial)
    extend = len(initial) < limits["max_research_candidates"] or direct < MIN_DIRECT
    window = min(start, now - timedelta(hours=48)) if extend else start
    chosen = list(current)
    # Carry-over competes on merit within a small allocation, even on busy days.
    carried = 0
    for score, stamp, item in sorted(reserve, key=lambda r: r[:2], reverse=True):
        if stamp >= window:
            chosen.append(dict(item, pool="extended"))
        elif score >= 50 and carried < 8 and host(item["url"]) != "news.google.com":
            chosen.append(dict(item, pool="carry"))
            carried += 1
        else:
            excluded["carry_limit" if score >= 50 and host(item["url"]) != "news.google.com"
                     else "carry_quality"] += 1
    if len(projects) > 6:
        excluded["project_limit"] = len(projects) - 6
    for _, _, item in sorted(projects, key=lambda r: r[:2], reverse=True)[:6]:
        chosen.append(dict(item, pool="discovery"))
    items = [dict(item, candidate_id=f"F{i:03d}") for i, item in enumerate(chosen, 1)]
    return items, dict(cadence="weekly" if weekly else "daily", snapshot_dates=sorted(snapshots),
                       as_of=now.isoformat(), previous=previous, base=start.isoformat(),
                       archive_count=sum(bool(i.get("archived_on")) for i in items), live_count=len(live),
                       window_start=window.isoformat(), carry_start=floor.isoformat(),
                       discovery_start=earliest.isoformat(), initial=len(initial), direct=direct,
                       extended=window < start, excluded=dict(excluded))


def search_plan(candidates, evidence):
    ok = {p["url"] for p in evidence if p["status"] == "ok"}
    usable = [c for c in candidates if c["url"] in ok or
              any(a["url"] in ok for a in c.get("also_reported", []))]
    strong = [c for c in usable if c.get("score", 0) >= 50 and not c.get("previous")]
    limit = 3 if len(usable) < MIN_DIRECT or len(strong) < 3 else 2 if len(strong) < 6 else 1
    return dict(max_calls=limit, with_text=len(usable), strong=len(strong))
