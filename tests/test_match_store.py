import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from app.models import MatchSummary, lane_frames, lane_stats, team_totals
from app.models.game_tags import TAGS_VERSION
from app.services.match_store import (
    COMPS_KEY,
    LANE_VERSION,
    STATS_KEY,
    SYNC_COUNT,
    TAGS_KEY,
    TEAM_KEY,
    MatchStore,
    sync_matches,
    timeline_frames,
    write_stats_file,
)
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
                {
                    "puuid": "someone",
                    "participantId": 1,
                    "teamId": 200,
                    "teamPosition": "BOTTOM",
                    "championName": "Ahri",
                    "win": not win,
                    "totalMinionsKilled": 150,
                    "goldEarned": 11000,
                    "magicDamageDealtToChampions": 9000,
                    "totalHeal": 3000,
                },
                {
                    "puuid": PUUID,
                    "participantId": 2,
                    "teamId": 100,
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
                    "physicalDamageDealtToChampions": 15000,
                    "magicDamageDealtToChampions": 8000,
                    "trueDamageDealtToChampions": 2000,
                    "totalHeal": 4000,
                    "totalDamageShieldedOnTeammates": 500,
                    "visionScore": 30,
                    "champLevel": 16,
                },
            ],
        },
    }


def fake_timeline(minutes=30):
    """Per minute, the opponent (participant 1) gets 300 gold, 7 CS and 350 XP
    and the player 350 gold, 8 CS and 400 XP. The player levels every 2
    minutes, the opponent every 3."""
    return {
        "metadata": {"participants": ["someone", PUUID]},
        "info": {
            "frames": [
                {
                    "timestamp": minute * 60_000 + 250,
                    "participantFrames": {
                        "1": {
                            "totalGold": 500 + minute * 300,
                            "minionsKilled": minute * 7,
                            "level": 1 + minute // 3,
                            "xp": minute * 350,
                        },
                        "2": {
                            "totalGold": 500 + minute * 350,
                            "minionsKilled": minute * 8,
                            "level": 1 + minute // 2,
                            "xp": minute * 400,
                            "damageStats": {
                                "totalDamageDoneToChampions": minute * 400,
                                "totalDamageTaken": minute * 500,
                            },
                        },
                    },
                }
                for minute in range(minutes + 1)
            ]
        },
    }


def fetch_fake_timeline(_match_id, _api_key, _region):
    return fake_timeline()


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

    def test_timeline_diffs_against_lane_opponent(self):
        opponent, frames = lane_frames(fake_match("NA1_1", 1), fake_timeline(), PUUID)

        self.assertEqual(opponent, "Ahri")
        self.assertEqual(frames[0].minute, 0)
        minute_15 = frames[15]
        self.assertEqual((minute_15.gold, minute_15.gold_diff), (5750, 750))
        self.assertEqual((minute_15.cs, minute_15.cs_diff), (120, 15))
        self.assertEqual((minute_15.level, minute_15.level_diff), (8, 2))
        self.assertEqual((minute_15.xp, minute_15.xp_diff), (6000, 750))

    def test_timeline_without_lane_opponent_has_no_diffs(self):
        match = fake_match("NA1_1", 1)
        match["info"]["participants"][0]["teamPosition"] = "MIDDLE"

        opponent, frames = lane_frames(match, fake_timeline(), PUUID)

        self.assertIsNone(opponent)
        self.assertEqual(frames[15].gold, 5750)
        self.assertIsNone(frames[15].gold_diff)

    def test_timeline_player_not_in_match(self):
        self.assertIsNone(lane_frames(fake_match("NA1_1", 1), fake_timeline(), "x"))


class LaneStatsTests(unittest.TestCase):
    def test_stats_at_15_against_lane_opponent(self):
        stats = lane_stats(fake_match("NA1_1", 1), fake_timeline(), PUUID)

        self.assertEqual(stats.minute, 15)
        self.assertEqual(stats.opponent, "Ahri")
        self.assertEqual((stats.gold, stats.opponent_gold), (5750, 5000))
        self.assertEqual(stats.gold_diff, 750)
        self.assertEqual(stats.damage_dealt, 6000)
        self.assertEqual(stats.damage_taken, 7500)

    def test_game_over_before_15_minutes(self):
        stats = lane_stats(fake_match("NA1_1", 1), fake_timeline(minutes=4), PUUID)

        self.assertIsNone(stats)

    def test_no_lane_opponent_leaves_gold_diff_empty(self):
        match = fake_match("NA1_1", 1)
        match["info"]["participants"][0]["teamPosition"] = "MIDDLE"

        stats = lane_stats(match, fake_timeline(), PUUID)

        self.assertIsNone(stats.opponent)
        self.assertIsNone(stats.gold_diff)
        self.assertEqual(stats.damage_dealt, 6000)

    def test_player_not_in_match(self):
        self.assertIsNone(lane_stats(fake_match("NA1_1", 1), fake_timeline(), "x"))


@patch(MATCH, side_effect=fetch_fake_match)
class SyncTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = MatchStore(Path(self._tmp.name))
        self.mock_timeline = patch(TIMELINE, side_effect=fetch_fake_timeline).start()
        self.addCleanup(patch.stopall)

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

    def test_sync_adds_15_minute_stats_without_keeping_timelines(self, _mock_match):
        with patch(IDS, return_value=["NA1_2", "NA1_1"]):
            result = self.sync()

        self.assertIsNone(result["error"])
        saved = self.store.history(PUUID)["matches"]
        self.assertEqual([m[STATS_KEY]["gold_diff"] for m in saved], [750, 750])
        self.assertEqual(self.mock_timeline.call_count, 2)
        self.assertFalse((Path(self._tmp.name) / "timelines").exists())

    def test_sync_keeps_compact_lane_timelines(self, _mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()

        tables = self.store.saved_lane_timelines("NA1_1")
        players = tables["players"]
        self.assertEqual(players[PUUID]["opponent"], "Ahri")
        self.assertEqual(players[PUUID]["team"], 100)
        _, frames = lane_frames(
            fetch_fake_match("NA1_1", "", ""),
            fetch_fake_timeline("NA1_1", "", ""),
            PUUID,
        )
        self.assertEqual(players[PUUID]["frames"], [asdict(frame) for frame in frames])
        self.assertIn("someone", players)
        self.assertEqual(
            tables["gold"]["points"][15], {"t": 900, "100": 5750, "200": 5000}
        )

    def test_old_lane_timeline_files_are_rebuilt(self, _mock_match):
        old = Path(self._tmp.name) / "lane_timelines" / "NA1_1.json"
        old.parent.mkdir(parents=True)
        old.write_text(json.dumps({PUUID: {"opponent": "Ahri", "frames": []}}))

        self.assertIsNone(self.store.saved_lane_timelines("NA1_1"))
        tables = self.store.lane_timelines("NA1_1", "key", "americas")

        self.assertEqual(tables["version"], LANE_VERSION)
        self.mock_timeline.assert_called_once()

    def test_sync_tags_carry_the_early_game_numbers(self, _mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()

        early = self.store.history(PUUID)["matches"][0][TAGS_KEY]["early"]
        # The fake player is ahead of their opponent at 15 minutes.
        self.assertEqual((early["gold_behind"], early["xp_behind"]), (-750, -750))
        self.assertEqual(early["score"], 0)

    def test_timeline_frames_read_the_lane_cache(self, _mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
        self.mock_timeline.reset_mock()

        entry = timeline_frames(self.store, "NA1_1", PUUID, "key", "americas")

        self.assertEqual(entry["opponent"], "Ahri")
        self.assertEqual(entry["gold_graph"]["points"][15]["diff"], 750)
        self.mock_timeline.assert_not_called()

    def test_lane_timelines_without_fetch(self, _mock_match):
        self.assertIsNone(
            self.store.lane_timelines("NA1_1", "key", "americas", fetch=False)
        )
        self.mock_timeline.assert_not_called()

    def test_stats_are_backfilled_once(self, _mock_match):
        summary = MatchSummary.from_match(fetch_fake_match("NA1_1", "", ""), PUUID)
        self.store.save_history(PUUID, [asdict(summary)], synced_at=1)

        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
            self.sync()

        self.mock_timeline.assert_called_once()
        saved = self.store.history(PUUID)["matches"]
        self.assertEqual(saved[0][STATS_KEY]["damage_taken"], 7500)

    def test_short_game_is_marked_without_stats(self, _mock_match):
        self.mock_timeline.side_effect = lambda *_: fake_timeline(minutes=3)

        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
            self.sync()

        self.assertIsNone(self.store.history(PUUID)["matches"][0][STATS_KEY])
        self.mock_timeline.assert_called_once()

    def test_timeline_failure_is_reported_and_retried(self, _mock_match):
        self.mock_timeline.side_effect = RiotAPIError(503, "Riot API rate limit")

        with patch(IDS, return_value=["NA1_1"]):
            result = self.sync()

        self.assertIn("rate limit", result["error"])
        self.assertNotIn(STATS_KEY, self.store.history(PUUID)["matches"][0])

        self.mock_timeline.side_effect = fetch_fake_timeline
        with patch(IDS, return_value=["NA1_1"]):
            result = self.sync()

        self.assertIsNone(result["error"])
        self.assertIn(STATS_KEY, self.store.history(PUUID)["matches"][0])

    def test_stats_file_lists_each_players_games(self, _mock_match):
        with patch(IDS, return_value=["NA1_2", "NA1_1"]):
            self.sync()
        self.mock_timeline.side_effect = lambda *_: fake_timeline(minutes=3)
        with patch(IDS, return_value=["NA1_3", "NA1_2", "NA1_1"]):
            self.sync()

        path = write_stats_file(
            self.store, [("Me#NA1", PUUID), ("Nobody#NA1", "puuid-nobody")]
        )

        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["minute"], 15)
        self.assertEqual(data["players"]["Nobody#NA1"], [])
        games = data["players"]["Me#NA1"]
        # NA1_3 ended before 15 minutes, so it is left out.
        self.assertEqual([g["match_id"] for g in games], ["NA1_2", "NA1_1"])
        self.assertEqual(games[0]["result"], "Win")
        self.assertEqual(games[0]["opponent"], "Ahri")
        self.assertEqual(
            [games[0][k] for k in ("gold_diff", "damage_dealt", "damage_taken")],
            [750, 6000, 7500],
        )
        self.assertEqual(games[0]["duration_seconds"], 1800)
        self.assertEqual(games[0]["team"]["heal_and_shield"], 4500)
        self.assertEqual(games[0]["enemy"]["heal_and_shield"], 3000)
        self.assertEqual(
            games[0]["diff"],
            {
                "cs": 62,
                "gold": 2000,
                "physical_damage": 15000,
                "magic_damage": -1000,
                "true_damage": 2000,
                "heal_and_shield": 1500,
            },
        )

    def test_team_comps_saved_and_backfilled(self, mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
        comps = self.store.history(PUUID)["matches"][0][COMPS_KEY]
        self.assertEqual(
            comps["ally"][3], {"champion": "Miss Fortune", "riot_id": None, "me": True}
        )
        self.assertEqual(comps["enemy"][3]["champion"], "Ahri")

        history = self.store.history(PUUID)
        del history["matches"][0][COMPS_KEY]
        self.store.save_history(PUUID, history["matches"], synced_at=1)
        self.mock_timeline.reset_mock()
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()

        self.mock_timeline.assert_not_called()
        self.assertEqual(self.store.history(PUUID)["matches"][0][COMPS_KEY], comps)

    def test_team_totals_backfilled_without_timeline_requests(self, mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
        history = self.store.history(PUUID)
        del history["matches"][0][TEAM_KEY]
        self.store.save_history(PUUID, history["matches"], synced_at=1)
        self.mock_timeline.reset_mock()

        with patch(IDS, return_value=["NA1_1"]):
            self.sync()

        self.mock_timeline.assert_not_called()
        totals = self.store.history(PUUID)["matches"][0][TEAM_KEY]
        self.assertEqual(totals["team"]["cs"], 212)
        self.assertEqual(totals["enemy"]["cs"], 150)

    def test_team_totals_missing_a_stat_are_recomputed(self, _mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
        history = self.store.history(PUUID)
        for side in ("team", "enemy"):
            del history["matches"][0][TEAM_KEY][side]["gold"]
        self.store.save_history(PUUID, history["matches"], synced_at=1)

        with patch(IDS, return_value=["NA1_1"]):
            self.sync()

        totals = self.store.history(PUUID)["matches"][0][TEAM_KEY]
        self.assertEqual(
            (totals["team"]["gold"], totals["enemy"]["gold"]), (13000, 11000)
        )

    def test_sync_saves_tags_and_recomputes_old_versions(self, mock_match):
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()
        summary = self.store.history(PUUID)["matches"][0]
        self.assertEqual(summary[TAGS_KEY]["version"], TAGS_VERSION)

        summary[TAGS_KEY] = {"version": TAGS_VERSION - 1, "tags": ["Leppy"]}
        self.store.save_history(PUUID, [summary], synced_at=1)
        self.mock_timeline.reset_mock()
        with patch(IDS, return_value=["NA1_1"]):
            self.sync()

        retagged = self.store.history(PUUID)["matches"][0][TAGS_KEY]
        self.assertEqual(retagged["version"], TAGS_VERSION)
        # The fake match has two players, so it can't be rated.
        self.assertEqual(retagged["tags"], [])
        self.mock_timeline.assert_not_called()


class TeamTotalsTests(unittest.TestCase):
    def test_adds_up_each_team(self):
        match = fake_match("NA1_1", 1)
        match["info"]["participants"].append(
            {
                "puuid": "teammate",
                "teamId": 100,
                "totalMinionsKilled": 20,
                "neutralMinionsKilled": 100,
                "goldEarned": 9000,
                "physicalDamageDealtToChampions": 5000,
                "totalHeal": 1000,
                "totalDamageShieldedOnTeammates": 2000,
            }
        )

        team, enemy = team_totals(match, PUUID)

        self.assertEqual(team.cs, 332)
        self.assertEqual((team.gold, enemy.gold), (22000, 11000))
        self.assertEqual(team.physical_damage, 20000)
        self.assertEqual(team.magic_damage, 8000)
        self.assertEqual(team.true_damage, 2000)
        self.assertEqual(team.heal_and_shield, 7500)
        self.assertEqual((enemy.cs, enemy.magic_damage), (150, 9000))

    def test_player_not_in_match(self):
        self.assertIsNone(team_totals(fake_match("NA1_1", 1), "stranger"))
