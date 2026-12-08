import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.services.riot_api import RiotAPIError
from app.services.site_export import (
    MARKER,
    ExportError,
    ExportReport,
    export_site,
    sync_all,
)
from tests.test_match_store import (
    IDS,
    MATCH,
    PUUID,
    TIMELINE,
    fetch_fake_match,
    fetch_fake_timeline,
)
from tests.test_matches_controller import make_config


class SiteExportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.app = create_app(make_config(self.root))
        self.out = self.root / "site"
        accounts = self.app.extensions["account_store"]
        for riot_id, puuid in (
            ("Player One#NA1", PUUID),
            ("Unfollowed#NA1", "puuid-unfollowed"),
        ):
            account = accounts.add(riot_id)
            accounts.record_puuid(account.key, *riot_id.split("#"), puuid)
        accounts.set_following("Unfollowed#NA1", False)
        patch(MATCH, side_effect=fetch_fake_match).start()
        self.mock_timeline = patch(TIMELINE, side_effect=fetch_fake_timeline).start()
        self.addCleanup(patch.stopall)
        with patch(IDS, return_value=["NA1_2", "NA1_1"]):
            self.app.test_client().post(f"/api/matches/by-puuid/{PUUID}/sync")

    def tearDown(self):
        self._tmp.cleanup()

    def read(self, name):
        return (self.out / name).read_text(encoding="utf-8")

    def test_writes_pages_and_data_without_puuids(self):
        report = export_site(self.app, self.out)

        self.assertEqual((report.players, report.games, report.timelines), (1, 2, 2))
        for page in ("index.html", "about/index.html", "lookups/index.html"):
            self.assertIn('data-static="true"', self.read(page))
        self.assertTrue((self.out / "static" / "js" / "app.js").exists())
        accounts = json.loads(self.read("data/accounts.json"))
        self.assertEqual(
            [(a["riot_id"], a["puuid"]) for a in accounts],
            [("Player One#NA1", "player-1")],
        )
        history = json.loads(self.read("data/matches/player-1.json"))
        self.assertEqual(history["puuid"], "player-1")
        self.assertEqual(len(history["matches"]), 2)
        timeline = json.loads(self.read("data/timelines/NA1_1_player-1.json"))
        self.assertEqual(timeline["opponent"], "Ahri")
        self.assertEqual(timeline["gold_graph"]["points"][15]["diff"], 750)
        for path in self.out.rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="ignore")
                self.assertNotIn(PUUID, text, path)
                self.assertNotIn("test-api-key", text, path)

    def test_pages_hide_syncing_and_editing(self):
        export_site(self.app, self.out)

        lookups = self.read("lookups/index.html")
        self.assertIn('id="match-history"', lookups)
        self.assertNotIn("gather-puuids", lookups)
        self.assertNotIn("sync-matches", lookups)
        self.assertNotIn("/tracked-accounts", self.read("index.html"))
        self.assertIn("Stats updated", self.read("index.html"))

    def test_missing_timelines_are_counted_without_fetching(self):
        for path in (self.root / "matches" / "lane_timelines").iterdir():
            path.unlink()
        self.mock_timeline.reset_mock()

        report = export_site(self.app, self.out, fetch_timelines=False)

        self.assertEqual((report.timelines, report.missing_timelines), (0, 2))
        self.mock_timeline.assert_not_called()

    def test_replaces_a_previous_export(self):
        export_site(self.app, self.out)
        (self.out / "old.txt").write_text("stale", encoding="utf-8")

        export_site(self.app, self.out)

        self.assertFalse((self.out / "old.txt").exists())
        self.assertTrue((self.out / MARKER).exists())

    def test_refuses_a_folder_it_did_not_make(self):
        self.out.mkdir()
        (self.out / "keep.txt").write_text("mine", encoding="utf-8")

        with self.assertRaises(ExportError):
            export_site(self.app, self.out)
        self.assertTrue((self.out / "keep.txt").exists())

    def test_leaked_key_fails_and_removes_the_folder(self):
        def leak(app, out_dir, report, fetch):
            (out_dir / "oops.json").write_text('"RGAPI-123"', encoding="utf-8")

        with patch("app.services.site_export._export", side_effect=leak):
            with self.assertRaises(ExportError):
                export_site(self.app, self.out)
        self.assertFalse(self.out.exists())

    def test_sync_stops_at_the_first_riot_failure(self):
        accounts = self.app.extensions["account_store"]
        account = accounts.add("Player Two#NA1")
        accounts.record_puuid(account.key, "Player Two", "NA1", "puuid-two")
        report = ExportReport(self.out)
        expired = RiotAPIError(502, "Riot API returned 401 Unauthorized.")

        with patch(IDS, side_effect=expired) as mock_ids:
            sync_all(self.app, report)

        self.assertEqual(mock_ids.call_count, 1)
        self.assertEqual(
            report.notes, ["Sync skipped: Riot API returned 401 Unauthorized."]
        )


if __name__ == "__main__":
    unittest.main()
