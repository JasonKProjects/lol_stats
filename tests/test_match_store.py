import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.models import MatchSummary, player_frames
from app.services.match_store import SYNC_COUNT, MatchStore, sync_matches
from app.services.riot_api import RiotAPIError

PUUID = "puuid-me"
IDS = "app.services.match_store.get_match_ids"
MATCH = "app.services.match_store.get_match"
TIMELINE = "app.services.match_store.get_match_timeline"


def fake_match(
    match_id: str,
    created_seconds: int,
    win=True,
    champion="MissFortune",
    queue_id=420,
):
    return {
        "metadata": {"matchId": match_id, "participants": ["someone", PUUID]},
        "info": {
            "gameCreation": created_seconds * 1000,
            "gameDuration": 1800,
            "queueId": queue_id,
            "gameMode": "CLASSIC",
            "participants": [
                {"puuid": "someone", "championName": "Ahri", "win": not win},
                {
                    "puuid": PUUID,
                    "championName": champion,
                    "teamPosition": "BOTTOM",
                    "win": win,
                    "kills": 7,
                    "deaths": 2,
                    "assists": 9,
                    "totalMinionsKilled": 200,
                    "neutralMinionsKilled": 12,
                    "goldEarned": 13000,
                    "totalDamageDealtToChampions": 25000,
                    "visionScore": 30,
                    "champLevel": 16,
                },
            ],
        },
    }


def created_seconds(match_number: int) -> int:
    return 1_700_000_000 + match_number * 3600


# NA1_20 (newest) down to NA1_1: a full first sync.
FULL_PAGE = [f"NA1_{n}" for n in range(SYNC_COUNT, 0, -1)]


def match_number(match_id: str) -> int:
    return int(match_id.split("_")[1])


def fetch_fake_match(match_id, _api_key, _region):
    # Higher match numbers are newer games.
    return fake_match(match_id, created_seconds(match_number(match_id)))


class MatchSummaryTests(unittest.TestCase):
    def test_summarizes_one_players_game(self):
        summary = MatchSummary.from_match(fake_match("NA1_1", 1000), PUUID)

        self.assertEqual(summary.champion, "Miss Fortune")
        self.assertEqual(summary.queue_id, 420)
        self.assertEqual(summary.queue, "Ranked Solo/Duo")
        self.assertEqual(summary.position, "Bottom")
        self.assertEqual(summary.cs, 212)
        self.assertEqual(summary.created_at, 1_000_000)
        self.assertTrue(summary.win)
        self.assertFalse(summary.remake)

    def test_special_champion_names(self):
        summary = MatchSummary.from_match(
            fake_match("NA1_1", 1000, champion="MonkeyKing"), PUUID
        )

        self.assertEqual(summary.champion, "Wukong")

    def test_player_not_in_match(self):
        self.assertIsNone(MatchSummary.from_match(fake_match("NA1_1", 1), "other"))

    def test_timeline_frames_for_player(self):
        timeline = {
            "metadata": {"participants": ["someone", PUUID]},
            "info": {
                "frames": [
                    {
                        "timestamp": 0,
                        "participantFrames": {
                            "2": {"totalGold": 500, "level": 1, "xp": 0}
                        },
                    },
                    {
                        "timestamp": 60_250,
                        "participantFrames": {
                            "2": {
                                "totalGold": 700,
                                "level": 2,
                                "xp": 300,
                                "minionsKilled": 4,
                                "jungleMinionsKilled": 1,
                            }
                        },
                    },
                ]
            },
        }

        frames = player_frames(timeline, PUUID)

        self.assertEqual([f.minute for f in frames], [0, 1])
        self.assertEqual(frames[1].gold, 700)
        self.assertEqual(frames[1].cs, 5)
        self.assertIsNone(player_frames(timeline, "stranger"))


@patch(MATCH, side_effect=fetch_fake_match)
class SyncTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = MatchStore(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def sync(self):
        return sync_matches(self.store, PUUID, "key", "americas")

    def test_first_sync_has_no_start_time(self, mock_match):
        with patch(IDS, return_value=["NA1_3", "NA1_2", "NA1_1"]) as mock_ids:
            result = self.sync()

        self.assertIsNone(mock_ids.call_args.kwargs["start_time"])
        self.assertEqual(mock_ids.call_args.kwargs["queue"], 420)
        self.assertEqual(mock_ids.call_args.kwargs["count"], SYNC_COUNT)
        self.assertEqual(result, {"new": 3, "may_have_gap": False, "error": None})
        saved = self.store.history(PUUID)
        self.assertEqual(
            [m["match_id"] for m in saved["matches"]], ["NA1_3", "NA1_2", "NA1_1"]
        )
        self.assertIsNotNone(saved["synced_at"])

    def test_next_sync_starts_after_newest_saved_game(self, mock_match):
        with patch(IDS, return_value=FULL_PAGE):
            self.sync()
        mock_match.reset_mock()

        with patch(IDS, return_value=["NA1_22", "NA1_21"]) as mock_ids:
            result = self.sync()

        self.assertEqual(
            mock_ids.call_args.kwargs["start_time"], created_seconds(20) + 1
        )
        self.assertEqual(result, {"new": 2, "may_have_gap": False, "error": None})
        self.assertEqual(mock_match.call_count, 2)
        saved = [m["match_id"] for m in self.store.history(PUUID)["matches"]]
        self.assertEqual(saved[:3], ["NA1_22", "NA1_21", "NA1_20"])
        self.assertEqual(len(saved), SYNC_COUNT + 2)

    def test_fewer_than_sync_count_saved_fills_from_newest(self, mock_match):
        with patch(IDS, return_value=["NA1_2", "NA1_1"]):
            self.sync()
        mock_match.reset_mock()

        with patch(IDS, return_value=["NA1_4", "NA1_3", "NA1_2", "NA1_1"]) as mock_ids:
            result = self.sync()

        self.assertIsNone(mock_ids.call_args.kwargs["start_time"])
        self.assertEqual(result, {"new": 2, "may_have_gap": False, "error": None})
        self.assertEqual(mock_match.call_count, 2)

    def test_full_page_after_previous_sync_flags_possible_gap(self, _mock_match):
        with patch(IDS, return_value=FULL_PAGE):
            self.sync()

        page = [f"NA1_{n}" for n in range(100 + SYNC_COUNT, 100, -1)]
        with patch(IDS, return_value=page):
            result = self.sync()

        self.assertTrue(result["may_have_gap"])

    def test_full_page_reaching_saved_games_has_no_gap(self, _mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()

        with patch(IDS, return_value=FULL_PAGE):
            result = self.sync()

        self.assertFalse(result["may_have_gap"])

    def test_already_saved_ids_are_not_fetched_again(self, mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
        mock_match.reset_mock()

        with patch(IDS, return_value=["NA1_2", "NA1_1"]):
            result = self.sync()

        self.assertEqual(result["new"], 1)
        mock_match.assert_called_once()

    def test_missing_match_is_skipped(self, mock_match):
        def lookup(match_id, api_key, region):
            if match_id == "NA1_2":
                raise RiotAPIError(404, "Riot match not found.")
            return fetch_fake_match(match_id, api_key, region)

        mock_match.side_effect = lookup
        with patch(IDS, return_value=["NA1_3", "NA1_2", "NA1_1"]):
            result = self.sync()

        self.assertEqual(result["new"], 2)
        self.assertIsNone(result["error"])

    def test_failure_keeps_older_games_so_next_sync_resumes(self, mock_match):
        with patch(IDS, return_value=FULL_PAGE):
            self.sync()
        new_page = ["NA1_24", "NA1_23", "NA1_22", "NA1_21"]

        def failing(match_id, api_key, region):
            if match_id == "NA1_23":
                raise RiotAPIError(503, "Riot API rate limit exceeded.")
            return fetch_fake_match(match_id, api_key, region)

        mock_match.side_effect = failing
        with patch(IDS, return_value=new_page):
            result = self.sync()

        self.assertEqual(result["new"], 2)
        self.assertIn("rate limit", result["error"])
        saved = [m["match_id"] for m in self.store.history(PUUID)["matches"]]
        self.assertEqual(saved[:2], ["NA1_22", "NA1_21"])

        mock_match.side_effect = fetch_fake_match
        with patch(IDS, return_value=["NA1_24", "NA1_23"]) as mock_ids:
            self.sync()

        self.assertEqual(
            mock_ids.call_args.kwargs["start_time"], created_seconds(22) + 1
        )
        saved = [m["match_id"] for m in self.store.history(PUUID)["matches"]]
        self.assertEqual(saved[:4], ["NA1_24", "NA1_23", "NA1_22", "NA1_21"])

    def test_skips_games_from_other_queues(self, mock_match):
        def lookup(match_id, api_key, region):
            if match_id == "NA1_2":
                return fake_match(match_id, 1_700_000_000, queue_id=440)
            return fetch_fake_match(match_id, api_key, region)

        mock_match.side_effect = lookup
        with patch(IDS, return_value=["NA1_2", "NA1_1"]):
            result = self.sync()

        self.assertEqual(result["new"], 1)
        saved = [m["match_id"] for m in self.store.history(PUUID)["matches"]]
        self.assertEqual(saved, ["NA1_1"])

    def test_history_hides_saved_non_solo_duo_games(self, _mock_match):
        self.store.save_history(
            PUUID,
            [
                {"match_id": "NA1_4", "queue_id": 440, "created_at": 4},
                {"match_id": "NA1_3", "queue_id": 420, "created_at": 3},
                # Saved before queue_id existed: matched by queue name.
                {"match_id": "NA1_2", "queue": "ARAM", "created_at": 2},
                {"match_id": "NA1_1", "queue": "Ranked Solo/Duo", "created_at": 1},
            ],
            synced_at=1,
        )

        saved = [m["match_id"] for m in self.store.history(PUUID)["matches"]]

        self.assertEqual(saved, ["NA1_3", "NA1_1"])

    def test_match_details_are_cached_on_disk(self, mock_match):
        self.store.match("NA1_9", "key", "americas")
        self.store.match("NA1_9", "key", "americas")

        mock_match.assert_called_once()
        cached = Path(self._tmp.name) / "matches" / "NA1_9.json"
        self.assertEqual(json.loads(cached.read_text())["metadata"]["matchId"], "NA1_9")

    def test_rejects_unsafe_match_id_for_cache_path(self, _mock_match):
        with self.assertRaises(RiotAPIError):
            self.store.match("../tracked_accounts", "key", "americas")
