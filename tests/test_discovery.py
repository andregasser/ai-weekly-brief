"""Offline selection, short editions and public project metadata."""
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from automation import curation, discovery, generate_weekly as gen, github_activity as gh
from automation import prepare_weekly_context as prep, render_weekly, selection_report, validate_weekly
from pipeline_fixture import brief, URL

NOW = datetime(2026, 9, 30, 8, tzinfo=timezone.utc)
LAST = (NOW - timedelta(hours=9)).isoformat()
LIMITS = dict(max_candidates=100, max_research_candidates=50, max_per_source=6)


def lead(i, hours=2, **fields):
    return dict(url=f"{URL}/{i}", source=f"Feed {i}", title=f"New open-source AI tool for Docker {i}",
                published_at=(NOW - timedelta(hours=hours)).isoformat()) | fields


def collect(items, past=(), history=()):
    return discovery.collect([dict(items=items)], history, NOW, LAST, LIMITS, past)


def short():
    doc = brief()
    doc["sections"][0]["stories"] = doc["sections"][0]["stories"][:1]
    doc["sections"][1]["kind"] = "discoveries"
    doc["sections"][1]["stories"][0]["sources"] = [dict(label="Project", url=URL + "/project")]
    doc["research_audit"]["claims"] = doc["research_audit"]["claims"][:2]
    doc["research_audit"]["claims"][1]["support"][0]["url"] = URL + "/project"
    doc["headline"] = dict(de="Recherche · Projekt", en="Research · Project")
    doc["visuals"] = []
    return doc


class WindowTests(unittest.TestCase):
    def test_floor_then_adaptive_extension_preserves_long_gaps(self):
        items, plan = collect([lead(1, 23), lead(2, 32), lead(3, -2)])
        self.assertTrue(plan["extended"])
        self.assertEqual(plan["base"], (NOW - timedelta(hours=24)).isoformat())
        self.assertEqual(plan["window_start"], (NOW - timedelta(hours=48)).isoformat())
        self.assertEqual([i.get("pool") for i in items], [None, "extended"])
        before = NOW - timedelta(days=5)
        self.assertEqual(discovery.bounds(NOW, before.isoformat()), (before, before))
        self.assertEqual(discovery.bounds(NOW, None)[0], NOW - timedelta(hours=48))
        _, busy = collect([lead(i) for i in range(55)])
        self.assertFalse(busy["extended"])

    def test_carry_and_discovery_exclude_published_and_expired(self):
        history = [dict(title={"en": "Already seen"}, urls=[lead(1)["url"]], date="2026-09-29")]
        saved = [dict(lead(i, age), archived_on="2026-09-28") for i, age in
                 [(1, 55), (2, 72), (3, 100), (4, 14 * 24), (5, 14 * 24 + 1)]]
        items, _ = collect([lead(9)], saved + saved, history)
        self.assertEqual({i["url"]: i.get("pool") for i in items},
                         {lead(9)["url"]: None, lead(2)["url"]: "carry",
                          lead(3)["url"]: "discovery", lead(4)["url"]: "discovery"})
        self.assertEqual(len(items), 4)

    def test_opinion_about_open_weights_is_not_an_older_project(self):
        items, windows = collect([lead(1, 125, title="American companies must protect open-weight AI from regulatory capture")])
        self.assertFalse(items)
        self.assertEqual(windows["excluded"], {"no_project": 1})

    def test_older_projects_still_considered_on_busy_days(self):
        items, windows = collect([lead(i) for i in range(110)] + [lead(200, 80), lead(201, 64)])
        self.assertFalse(windows["extended"])
        candidates, log = curation.shortlist(items, [], 100, 6)
        self.assertTrue({"carry", "discovery"} <= {c.get("pool") for c in candidates[:50]})
        self.assertEqual(len(log), 112)

    def test_read_older_snapshot_skip_bad_or_inherited_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "2026-09-30/run.test/.ai-weekly"
            src = Path(tmp) / "2026-09-29/run.test/.ai-weekly"
            src.mkdir(parents=True)
            gen.write(src / "feed-items.json", dict(run_date="2026-09-29", items=[
                lead(1, 32), lead(2, 51, archived_on="2026-09-28"), lead(3, published_at=None)]))
            self.assertEqual(list(discovery.archived(target, "2026-09-30")),
                             [dict(lead(1, 32), archived_on="2026-09-29")])

    def test_research_budget_with_incomplete_evidence(self):
        candidates = [dict(lead(i), score=60) for i in range(12)]
        for available, strong, limit in [(12, 7, 1), (9, 4, 2), (7, 7, 3), (12, 2, 3)]:
            packet = [dict(c, score=60 if i < strong else 20) for i, c in enumerate(candidates)]
            evidence = [dict(url=c["url"], status="ok") for c in candidates[:available]]
            plan = discovery.search_plan(packet, evidence)
            self.assertEqual(plan["max_calls"], limit)
            self.assertIn(("ONE", "TWO", "THREE")[limit-1] + " web tool call",
                          gen.research_prompt(dict(web_budget=plan)))
        self.assertIn("at most ONE web tool call", gen.REVIEW)

    def test_audit_includes_low_score_misses_and_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items, windows = collect([lead(1, title="Example AI article")])
            snap = dict(items=items, windows=windows, history=[], limits=LIMITS)
            gen.write(root / "feed-items.json", snap)
            _, log = selection_report.shortlist(snap)
            log[0].update(in_research=True, retrieval="HTTP 403")
            selection_report.render(root, "2026-09-30", log, {
                "decisions": {"F001": {"code": "insufficient_evidence"}}, "coverage_gaps": ["<script>"]})
            report = (root / "selection.md").read_text()
            for word in ["Auf 48 Stunden erweitert", "Belege fehlen · 1", "HTTP 403",
                         "Weitere verpasste Themen", "Example AI article", "&lt;script&gt;"]:
                self.assertIn(word, report)


class OriginalSources(unittest.TestCase):
    def test_publisher_only_and_matching_feeds(self):
        proxy = "https://news.google.com/rss/articles/example"
        publisher = "https://www.example.org"
        self.assertEqual(discovery.google_link(proxy, f'<a href="{URL}">Read</a>', publisher), URL)
        self.assertEqual(discovery.google_link(proxy+"?url="+URL, "", publisher), URL)
        for url in ["https://notexample.org/test", "https://example.org/", "http://127.0.0.1/test"]:
            self.assertEqual(discovery.google_link(proxy, f'<a href="{url}">Read</a>', publisher), proxy)
        title = "New open-source AI tool for Docker makes local inference cheaper"
        items = [lead(1, url=proxy, title=title + " - News"), lead(2, title=title)]
        discovery.originals(items)
        selected, _ = curation.shortlist(items, [], 100, 6)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["source"], "Feed 2")

    @patch.object(prep.urllib.request, "urlopen")
    def test_rss_original_replaces_google_url(self, request):
        request.return_value = io.BytesIO(b"""<rss><channel><item><title>AI news</title>
            <link>https://news.google.com/rss/articles/a</link><source url="https://example.org">News</source>
            <description><![CDATA[<a href="https://example.org/evidence">Original</a>]]></description>
            </item></channel></rss>""")
        feed = prep.fetch_feed(dict(name="Search", url=URL, feed=URL), NOW)
        self.assertEqual(feed["items"][0]["url"], URL)
        self.assertIn("news.google.com", feed["items"][0]["google_url"])

    @patch.object(gh, "read")
    def test_release_and_commit_are_distinct_and_failures_are_harmless(self, read):
        page = "https://github.com/owner/tool"
        read.return_value = dict(tag_name="v1", published_at=LAST, html_url=page+"/releases/tag/v1")
        result = gh.check("owner/tool", "v1", NOW)
        self.assertEqual(result["kind"], "release")
        self.assertEqual(result["date"], LAST)
        read.side_effect = [[], [dict(html_url=page+"/commit/abc", commit={
            "message": "Add model support", "committer": {"date": LAST}})]]
        self.assertEqual(gh.check("owner/tool", None, NOW)["kind"], "commit")
        read.side_effect = TimeoutError()
        self.assertEqual(gh.check("owner/tool", None, NOW)["kind"], "unavailable")
        self.assertIsNone(gh.repository("https://github.com.example.org/owner/tool"))

    @patch.object(gh, "check", return_value=dict(kind="unavailable"))
    def test_metadata_bounded_and_deduplicated(self, check):
        items = [lead(i, url=f"https://github.com/acme/tool{i}") for i in range(20)]
        gh.enrich(items + items, NOW)
        self.assertEqual(check.call_count, gh.LIMIT)


class ShortEdition(unittest.TestCase):
    def test_two_stories_end_to_end_and_no_unverified_second_claim(self):
        doc = short()
        pages = [URL, URL+"/project"]
        gen.validate_draft(doc, doc["date"], set(pages))
        for lang, label in (("de", "Neu entdeckt"), ("en", "New Discoveries")):
            output = render_weekly.render(doc, lang)
            self.assertIn(label, output)
            self.assertEqual(validate_weekly.validate_newsletter(output, lang),
                             [("models", 1), ("discoveries", 1)])
        doc["research_audit"]["claims"][1]["support"][0]["url"] = URL
        with self.assertRaisesRegex(ValueError, "distinct supporting"):
            gen.validate_draft(doc, doc["date"], set(pages))
        doc["sections"].pop()
        with self.assertRaisesRegex(ValueError, "2–16"):
            gen.validate_draft(doc, doc["date"], set(pages))

    def test_invalid_discovery_does_not_block_two_independent_stories(self):
        stories = [dict(id=str(i), title="Example", why="Measurable", reader_value="try",
                        sources=[dict(url=f"{URL}/{i}")]) for i in range(3)]
        stories[2].update(category="discoveries", discovery_date="2026-09-01")
        result = gen.screen_stories(dict(stories=stories, publish=True), research={"run_date": "2026-09-30"})
        self.assertTrue(result["publish"])
        self.assertEqual(result["stories"], stories[:2])
        self.assertIn("14 days", result["rejected"][0]["reason"])

    def test_previous_release_and_repository_are_one_project(self):
        first = "https://github.com/Acme/Tool/releases/tag/1.0"
        new = "https://github.com/acme/tool"
        self.assertEqual(gen.project_keys([first]), gen.project_keys([new]))
        with tempfile.TemporaryDirectory() as tmp, patch.object(gen, "ROOT", Path(tmp)):
            gen.write(Path(tmp)/"data/research/2026-09-01.json", {"selection": {"items": [{"urls": [first]}]}})
            self.assertIn("/acme/tool", gen.published_projects("2026-09-30"))
            self.assertFalse(gen.published_projects("2026-09-01"))

    def test_two_story_generation_and_discovery_constraints(self):
        doc = short()
        stories, candidates, decisions = [], [], []
        for i, section in enumerate(doc["sections"]):
            item = section["stories"][0]
            item["research_id"] = str(i)
            stories.append(dict(id=str(i), title=item["title"]["en"], category=section["kind"],
                                sources=item["sources"], why="Useful locally", reader_value="try",
                                news_value="finding", changed="Measured speed", discovery_date="2026-09-17"))
            candidates.append(dict(candidate_id=f"F{i}", url=item["sources"][0]["url"]))
            decisions.append([f"F{i}", "selected", str(i)])
        dossier = dict(publish=True, stories=stories, decisions=decisions)
        for bad in ["2026-09-15", "2026-10-01", ""]:
            stories[1]["discovery_date"] = bad
            with self.assertRaisesRegex(ValueError, "14 days|discovery_date"):
                gen.check_discoveries(doc, dossier, doc["date"])
        stories[1]["discovery_date"] = "2026-09-17"
        with self.assertRaisesRegex(ValueError, "previously covered"):
            gen.check_discoveries(doc, dict(dossier, previous_coverage={"1": {}}), doc["date"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, data in {
                "research-input": dict(schema_version=4, candidates=candidates, run_date=doc["date"],
                                       coverage={}, web_budget={"max_calls": 3}),
                "editorial-context": dict(run_date=doc["date"]),
                "evidence": [dict(url=c["url"], status="ok", text="Evidence") for c in candidates],
            }.items():
                gen.write(root / (key + ".json"), data)
            client = Mock()
            client.call.side_effect = [dossier, doc, dict(approved=True, issues=[], checks=["Verified"])]
            gen.generate(doc["date"], root, client)
            self.assertEqual(len(json.loads((root/"selection-review.json").read_text())["approved"]), 2)
            self.assertIn("at most THREE", client.call.call_args_list[0].args[1])
