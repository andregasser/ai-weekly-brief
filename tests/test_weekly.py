"""A single Sunday edition based on the live feeds and the week's saved leads."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from automation import discovery, generate_weekly, prepare_weekly_context as prepare, render_weekly
from pipeline_fixture import brief, URL


NOW = datetime(2027, 1, 3, 7, tzinfo=timezone.utc)
LIMITS = dict(max_candidates=100, max_research_candidates=50, max_per_source=6)


def article(name, stamp, **extra):
    return dict(title=name, url=f"{URL}/{name}", source="Example", published_at=stamp, **extra)


class WeeklyTests(unittest.TestCase):
    def test_local_week_start_across_midnight_and_daylight_saving(self):
        for end, start in [
                ("2027-03-28T06:00:15+00:00", "2027-03-21T07:00:00+00:00"),
                ("2027-10-31T07:00:15+00:00", "2027-10-24T06:00:00+00:00"),
                ("2027-01-03T07:00:15+00:00", "2026-12-27T07:00:00+00:00")]:
            self.assertEqual(discovery.weekly_start(datetime.fromisoformat(end)).isoformat(), start)

    def test_snapshot_reaches_sunday_without_prefetch_or_fabricated_dates(self):
        monday = article("Monday", "2026-12-28T07:00:00+00:00")
        repeat = article("Update", "2026-12-28T10:00:00+00:00")
        benchmark = article("Benchmark", "2026-12-28", benchmark_kind="article")
        project = article("Project", None)
        feed = dict(source="Example", status="ok", url=URL, items=[monday, repeat, benchmark, project])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            day = root / "2026-12-28/run.collect/.ai-weekly"
            sunday = root / "2027-01-03/run.weekly/.ai-weekly"
            with patch.object(prepare, "source_catalog", return_value=[dict(name="Example", feed=URL)]), \
                 patch.object(prepare, "fetch_feed", return_value=feed), \
                 patch.object(prepare, "prefetch") as prefetch:
                prepare.build("2026-12-28", day, collect_only=True)
                prefetch.assert_not_called()
            self.assertEqual([f.name for f in day.iterdir()], ["feed-items.json"])
            self.assertEqual(json.loads((day / "feed-items.json").read_text())["feeds"][0]["items_seen"], 4)
            live = dict(items=[dict(repeat, title="Updated"), article("Future", "2027-01-03T08:00:00+00:00"),
                               article("Old", "2026-12-27T06:59:59+00:00")])
            saved = discovery.archived(sunday, "2027-01-03", weekly=True)
            items, window = discovery.collect([live], [], NOW, "2027-01-01T07:00:00+00:00",
                                              LIMITS, saved, weekly=True)
            self.assertEqual([i["title"] for i in items], ["Updated", "Monday", "Benchmark", "Project"])
            self.assertIsNone(items[-1]["published_at"])
            self.assertEqual(items[1]["archived_on"], "2026-12-28")
            self.assertEqual(window["archive_count"], 3)
            self.assertEqual(window["snapshot_dates"], ["2026-12-28"])
            self.assertEqual(window["window_start"], "2026-12-27T07:00:00+00:00")
            self.assertEqual(window["cadence"], "weekly")

    def test_weekly_run_can_read_pre_migration_snapshots(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = root / "2027-01-01/run.old/.ai-daily"
            old.mkdir(parents=True)
            item = article("Migration", "2027-01-01T07:00:00+00:00")
            (old / "feed-items.json").write_text(json.dumps(dict(run_date="2027-01-01", items=[item])))
            output = root / "2027-01-03/run.new/.ai-weekly"
            self.assertEqual(list(discovery.archived(output, "2027-01-03", weekly=True)),
                             [dict(item, archived_on="2027-01-01")])

    def test_failed_collection_does_not_mask_an_earlier_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            failed = dict(source="Example", status="error", url=URL, items=[], error="offline")
            with patch.object(prepare, "source_catalog", return_value=[dict(name="Example", feed=URL)]), \
                 patch.object(prepare, "fetch_feed", return_value=failed):
                with self.assertRaisesRegex(ValueError, "No successful feeds"):
                    prepare.build("2027-01-01", out, collect_only=True)
            self.assertFalse((out / "feed-items.json").exists())

    def test_sunday_is_a_single_bilingual_newsletter(self):
        doc = brief()
        doc["date"] = "2026-10-04"
        doc["updated_at"] = "2026-10-04T08:00:00+02:00"
        generate_weekly.validate_draft(doc, doc["date"], {URL})
        render_weekly.validate_brief(doc, doc["date"])
        for lang, heading in (("de", "Konzept der Woche"), ("en", "Concept of the Week")):
            self.assertEqual(render_weekly.render(doc, lang).count(heading), 1)
