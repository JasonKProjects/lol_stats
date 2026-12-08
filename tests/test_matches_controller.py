import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from tests.test_match_store import (
    IDS,
    MATCH,
    PUUID,
    TIMELINE,
    fetch_fake_match,
    fetch_fake_timeline,
)


def make_config(directory: Path, api_key: str = "test-api-key"):
    class TestConfig:
        TESTING = True
        SECRET_KEY = "test-secret"
        RIOT_API_KEY = api_key
        RIOT_REGION = "americas"
        TRACKED_ACCOUNTS = []
        ACCOUNTS_FILE = directory / "accounts.json"
        MATCHES_DIR = directory / "matches"

    return TestConfig


class MatchesApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.app = create_app(make_config(Path(self._tmp.name)))
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def test_saved_history_starts_empty(self):
        response = self.client.get(f"/api/matches/by-puuid/{PUUID}")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json["synced_at"])
        self.assertEqual(response.json["matches"], [])

    @patch(TIMELINE, side_effect=fetch_fake_timeline)
    @patch(MATCH, side_effect=fetch_fake_match)
    @patch(IDS, return_value=["NA1_2", "NA1_1"])
    def test_sync_returns_history_and_record(self, _ids, _match, _timeline):
        response = self.client.post(f"/api/matches/by-puuid/{PUUID}/sync")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json["sync"]["error"])
        self.assertEqual(response.json["sync"]["new"], 2)
        self.assertEqual(response.json["saved_count"], 2)
        self.assertEqual((response.json["wins"], response.json["losses"]), (2, 0))
        self.assertEqual(response.json["matches"][0]["match_id"], "NA1_2")

        saved = self.client.get(f"/api/matches/by-puuid/{PUUID}").json
        self.assertEqual(saved["saved_count"], 2)

    @patch(TIMELINE, side_effect=fetch_fake_timeline)
    @patch(MATCH, side_effect=fetch_fake_match)
    @patch(IDS, return_value=["NA1_1"])
    def test_sync_writes_stats_for_followed_accounts(self, _ids, _match, _timeline):
        accounts = self.app.extensions["account_store"]
        for riot_id, puuid in (
            ("Player One#NA1", PUUID),
            ("Unfollowed#NA1", "puuid-x"),
        ):
            account = accounts.add(riot_id)
            accounts.record_puuid(account.key, *riot_id.split("#"), puuid)
        accounts.set_following("Unfollowed#NA1", False)

        self.client.post(f"/api/matches/by-puuid/{PUUID}/sync")

        stats_path = Path(self._tmp.name) / "matches" / "stats_at_15.json"
        players = json.loads(stats_path.read_text(encoding="utf-8"))["players"]
        self.assertEqual(list(players), ["Player One#NA1"])
        self.assertEqual(players["Player One#NA1"][0]["gold_diff"], 750)

    @patch(TIMELINE, side_effect=fetch_fake_timeline)
    @patch(MATCH, side_effect=fetch_fake_match)
    def test_timeline_for_player_with_lane_diffs(self, _match, _timeline):
        response = self.client.get(f"/api/matches/NA1_5/timeline?puuid={PUUID}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["opponent"], "Ahri")
        self.assertEqual(response.json["frames"][15]["gold_diff"], 750)
        self.assertEqual(response.json["frames"][15]["cs_diff"], 15)
        point = response.json["gold_graph"]["points"][15]
        self.assertEqual(point, {"t": 900, "ally": 5750, "enemy": 5000, "diff": 750})

    def test_rejects_bad_ids(self):
        self.assertEqual(
            self.client.get("/api/matches/by-puuid/bad!id").status_code, 400
        )
        response = self.client.get("/api/matches/NA1_5/timeline?puuid=")
        self.assertEqual(response.status_code, 400)

    def test_sync_without_api_key(self):
        client = create_app(make_config(Path(self._tmp.name), api_key="")).test_client()

        response = client.post(f"/api/matches/by-puuid/{PUUID}/sync")

        self.assertEqual(response.status_code, 503)
