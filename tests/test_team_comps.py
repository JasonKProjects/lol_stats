import unittest

from app.models import team_comps
from tests.test_game_tags import game


def champions(slots):
    return [slot["champion"] if slot else None for slot in slots]


class TeamCompsTests(unittest.TestCase):
    def setUp(self):
        self.match = game()
        champs = {
            ("TOP", 100): "Aatrox",
            ("JUNGLE", 100): "LeeSin",
            ("MIDDLE", 100): "Ahri",
            ("BOTTOM", 100): "Jinx",
            ("UTILITY", 100): "Leona",
            ("TOP", 200): "Garen",
            ("JUNGLE", 200): "Vi",
            ("MIDDLE", 200): "Velkoz",
            ("BOTTOM", 200): "Caitlyn",
            ("UTILITY", 200): "Lux",
        }
        # Shuffle the order Riot lists players in; roles decide the slots.
        participants = self.match["info"]["participants"]
        participants.reverse()
        for p in participants:
            p["championName"] = champs[(p["teamPosition"], p["teamId"])]

    def test_both_teams_by_role_from_the_players_side(self):
        comps = team_comps(self.match, "utility-100")

        self.assertEqual(
            champions(comps["ally"]), ["Aatrox", "Lee Sin", "Ahri", "Jinx", "Leona"]
        )
        self.assertEqual(
            champions(comps["enemy"]), ["Garen", "Vi", "Vel'Koz", "Caitlyn", "Lux"]
        )
        self.assertEqual([slot["me"] for slot in comps["ally"]], [False] * 4 + [True])
        self.assertEqual(comps["ally"][4]["riot_id"], "Utility 100#NA1")

    def test_flips_for_the_other_team(self):
        comps = team_comps(self.match, "top-200")

        self.assertEqual(champions(comps["ally"])[0], "Garen")
        self.assertTrue(comps["ally"][0]["me"])
        self.assertFalse(any(slot["me"] for slot in comps["enemy"]))

    def test_players_without_a_role_fill_free_slots(self):
        for p in self.match["info"]["participants"]:
            if p["teamId"] == 200 and p["teamPosition"] in ("JUNGLE", "UTILITY"):
                p["teamPosition"] = ""

        enemy = champions(team_comps(self.match, "top-100")["enemy"])

        self.assertEqual(enemy[0], "Garen")
        self.assertEqual(sorted([enemy[1], enemy[4]]), ["Lux", "Vi"])

    def test_player_not_in_match(self):
        self.assertIsNone(team_comps(self.match, "someone-else"))


if __name__ == "__main__":
    unittest.main()
