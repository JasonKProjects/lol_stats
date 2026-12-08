import unittest
from unittest.mock import patch

from app.models.game_tags import TAGS_VERSION, PlayerRating, game_tags, player_tags

ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")


def player(role, team_id, win, **stats):
    base = {
        "puuid": f"{role.lower()}-{team_id}",
        "riotIdGameName": f"{role.title()} {team_id}",
        "riotIdTagline": "NA1",
        "championName": "Ahri",
        "teamPosition": role,
        "teamId": team_id,
        "win": win,
        "kills": 4,
        "deaths": 4,
        "assists": 6,
        "totalDamageDealtToChampions": 20000,
        "goldEarned": 11000,
        "totalDamageTaken": 20000,
        "damageSelfMitigated": 10000,
        "damageDealtToObjectives": 5000,
        "visionScore": 25,
        "totalMinionsKilled": 150,
        "neutralMinionsKilled": 10,
    }
    base.update(stats)
    return base


def game(minutes=30, overrides=None):
    """Team 100 wins. overrides maps (role, team_id) to stat changes."""
    overrides = overrides or {}
    participants = [
        player(role, team_id, team_id == 100, **overrides.get((role, team_id), {}))
        for team_id in (100, 200)
        for role in ROLES
    ]
    return {"info": {"gameDuration": minutes * 60, "participants": participants}}


CARRY = {
    "kills": 20,
    "deaths": 1,
    "assists": 8,
    "totalDamageDealtToChampions": 60000,
    "goldEarned": 20000,
    "damageDealtToObjectives": 20000,
}
FED_BY_TEAM = {
    "kills": 0,
    "deaths": 12,
    "assists": 2,
    "totalDamageDealtToChampions": 5000,
    "goldEarned": 6000,
    "totalDamageTaken": 8000,
    "damageSelfMitigated": 2000,
    "damageDealtToObjectives": 500,
    "visionScore": 5,
    "totalMinionsKilled": 60,
}


# The mid lane is best, but the jungler and ADC also had big games.
STRONG_TEAM = {
    ("MIDDLE", 100): dict(CARRY, kills=22),
    ("JUNGLE", 100): CARRY,
    ("BOTTOM", 100): CARRY,
}


class GameTagsTests(unittest.TestCase):
    def test_mvp_is_the_best_player_on_the_winning_team(self):
        tags = game_tags(game(overrides={("MIDDLE", 100): CARRY}))

        self.assertEqual(tags["mvp"].puuid, "middle-100")
        self.assertEqual(len(tags["ratings"]), 10)

    def test_hard_carry_needs_the_rest_of_the_team_to_be_weak(self):
        weak = {"kills": 1, "assists": 3, "totalDamageDealtToChampions": 12000}
        carried = {(role, 100): weak for role in ROLES if role != "MIDDLE"}
        carried[("MIDDLE", 100)] = CARRY

        tags = game_tags(game(overrides=carried))

        self.assertEqual(tags["hard_carry"].puuid, "middle-100")

    def test_no_hard_carry_when_teammates_also_played_well(self):
        tags = game_tags(game(overrides=STRONG_TEAM))

        self.assertEqual(tags["mvp"].puuid, "middle-100")
        self.assertIsNone(tags["hard_carry"])

    def test_hard_carry_cutoffs(self):
        # Winning-team impacts from a real 9/1/4 top-lane game that should
        # count: the MVP at 1.2998 (shown as 1.30) while the other four
        # average about 0.90.
        def ratings(mvp_impact):
            impacts = [mvp_impact, 0.96, 0.94, 0.87, 0.84]
            return [
                PlayerRating(f"p{i}", f"P{i}#NA1", "Ahri", role.title(), True, value, 0)
                for i, (role, value) in enumerate(zip(ROLES, impacts, strict=True))
            ] + [
                PlayerRating(f"e{i}", f"E{i}#NA1", "Ahri", role.title(), False, 1.0, 0)
                for i, role in enumerate(ROLES)
            ]

        for mvp_impact, expected in ((1.2998, "p0"), (1.294, None)):
            with self.subTest(mvp_impact=mvp_impact):
                with patch(
                    "app.models.game_tags.rate_game", return_value=ratings(mvp_impact)
                ):
                    tags = game_tags({})
                hard_carry = tags["hard_carry"]
                self.assertEqual(hard_carry and hard_carry.puuid, expected)

    def test_leppy_on_a_win_after_losing_lane_badly(self):
        tags = game_tags(game(overrides={("TOP", 100): FED_BY_TEAM}))

        self.assertEqual([r.puuid for r in tags["leppy"]], ["top-100"])

    def test_support_can_be_leppy(self):
        support = dict(FED_BY_TEAM, visionScore=10)
        tags = game_tags(game(overrides={("UTILITY", 100): support}))

        self.assertEqual([r.puuid for r in tags["leppy"]], ["utility-100"])

    def test_losing_team_gets_no_tags(self):
        tags = game_tags(game(overrides={("TOP", 200): FED_BY_TEAM}))

        self.assertNotIn("top-200", [r.puuid for r in tags["leppy"]])
        self.assertTrue(tags["mvp"].win)

    def test_games_under_15_minutes_are_skipped(self):
        self.assertEqual(game_tags(game(minutes=14))["ratings"], [])
        self.assertEqual(len(game_tags(game(minutes=15))["ratings"]), 10)

    def test_missing_role_skips_the_game(self):
        match = game()
        match["info"]["participants"][0]["teamPosition"] = ""

        self.assertIsNone(game_tags(match)["mvp"])

    def test_player_tags_for_mvp_and_teammate(self):
        match = game(overrides=STRONG_TEAM)

        mvp = player_tags(match, "middle-100")
        teammate = player_tags(match, "top-100")
        enemy = player_tags(match, "top-200")

        self.assertEqual(mvp["version"], TAGS_VERSION)
        self.assertEqual(mvp["tags"], ["MVP"])
        self.assertEqual(teammate["tags"], [])
        self.assertEqual(
            teammate["mvp"], {"riot_id": "Middle 100#NA1", "champion": "Ahri"}
        )
        # No MVP shown on losses.
        self.assertIsNone(enemy["mvp"])
        self.assertIsNotNone(enemy["impact"])

    def test_player_tags_for_short_game(self):
        tags = player_tags(game(minutes=10), "top-100")

        self.assertEqual((tags["impact"], tags["tags"], tags["mvp"]), (None, [], None))


class EarlyLeppyTests(unittest.TestCase):
    def test_far_behind_at_15_on_a_win_is_leppy(self):
        tags = player_tags(game(), "top-100", gold_diff_at_15=-1300)

        self.assertEqual(tags["tags"], ["Leppy"])
        self.assertEqual(tags["leppy_reason"], "early")

    def test_cutoff_depends_on_role(self):
        # 900 behind is a lot for a support but not for a top laner.
        match = game(overrides={("MIDDLE", 100): CARRY})

        self.assertIn("Leppy", player_tags(match, "utility-100", -900)["tags"])
        self.assertNotIn("Leppy", player_tags(match, "top-100", -900)["tags"])

    def test_no_early_leppy_on_a_loss(self):
        tags = player_tags(game(), "top-200", gold_diff_at_15=-3000)

        self.assertEqual(tags["tags"], [])

    def test_mvp_who_came_back_is_not_leppy(self):
        match = game(overrides=STRONG_TEAM)

        tags = player_tags(match, "middle-100", gold_diff_at_15=-3000)

        self.assertEqual(tags["tags"], ["MVP"])
        self.assertIsNone(tags["leppy_reason"])

    def test_whole_game_leppy_keeps_its_reason(self):
        match = game(overrides={("TOP", 100): FED_BY_TEAM})

        tags = player_tags(match, "top-100", gold_diff_at_15=-3000)

        self.assertEqual(tags["leppy_reason"], "game")
