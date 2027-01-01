"""Bounded, unauthenticated GitHub date checks for public project leads."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import re
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, build_opener

try:
    from .discovery import instant
    from .fetch_evidence import PublicRedirect, public_url
except ImportError:
    from discovery import instant
    from fetch_evidence import PublicRedirect, public_url

LIMIT = 6


def repository(url):
    parts = urlsplit(url)
    if parts.hostname != "github.com":
        return None
    match = re.fullmatch(r"/([A-Za-z0-9-]+/[\w.-]+)(?:/releases/tag/([^?#]+?))?/?", parts.path)
    if match and match[1].split("/")[1] not in {".", ".."}:
        return match[1], match[2]


def read(url):
    request = Request(public_url(url), headers={"User-Agent": "AI-Weekly-Brief/1.0",
                                                "Accept": "application/vnd.github+json"})
    with build_opener(PublicRedirect()).open(request, timeout=4) as response:
        if urlsplit(response.url).hostname != "api.github.com":
            raise ValueError("Unexpected GitHub API host")
        return json.loads(response.read(256_000))


def check(repo, tag, now):
    base = f"https://api.github.com/repos/{repo}/"
    try:
        path = "releases/tags/" + quote(unquote(tag), safe="") if tag else "releases?per_page=3"
        data = read(base + path)
        for row in [data] if tag else data:
            if row.get("draft") or (tag and row["tag_name"] != unquote(tag)):
                continue
            stamp = instant(row.get("published_at"))
            if stamp and now - timedelta(days=14) <= stamp <= now:
                return dict(kind="prerelease" if row.get("prerelease") else "release",
                            date=stamp.isoformat(), url=row["html_url"], tag=row["tag_name"][:90])
        if not tag:
            for row in read(base + "commits?per_page=1"):
                stamp = instant(row["commit"]["committer"]["date"])
                if stamp and now - timedelta(days=14) <= stamp <= now:
                    return dict(kind="commit", date=stamp.isoformat(), url=row["html_url"],
                                summary=row["commit"]["message"].split("\n")[0][:130])
        return dict(kind="no_recent_record")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return dict(kind="unavailable")


def enrich(candidates, now):
    # Prefer undated repositories. One check per repository before checking more tags.
    projects = {}
    for item in sorted(candidates, key=lambda i: bool(i.get("published_at"))):
        key = repository(item["url"])
        if key:
            projects.setdefault(key[0].casefold(), (item, key))
    selected = list(projects.values())[:LIMIT]
    with ThreadPoolExecutor(max_workers=LIMIT) as pool:
        checks = [(item, pool.submit(check, *key, now)) for item, key in selected]
        for item, result in checks:
            item["github_activity"] = result.result()
