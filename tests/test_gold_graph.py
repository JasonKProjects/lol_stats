import unittest

from app.models.gold_graph import gold_graph, team_gold
from tests.test_match_store import fake_match, fake_timeline


def timeline_with_events(events):
    timeline = fake_timeline(minutes=3)
    timeline["info"]["frames"][2]["events"] = events
    return timeline


# Participant 2 (the player) is on team 100, participant 1 on team 200.
MATCH = fake_match("NA1_1", 1_700_000_000)


class TeamGoldTests(unittest.TestCase):
    def test_sums_each_teams_gold_per_frame(self):
        data = team_gold(MATCH, fake_timeline(minutes=15))

        self.assertEqual(data["points"][0], {"t": 0, "100": 500, "200": 500})
        self.assertEqual(data["points"][15], {"t": 900, "100": 5750, "200": 5000})

    def test_kills_go_to_the_killers_team(self):
        events = [
            {
                "type": "CHAMPION_KILL",
                "timestamp": 95_400,
                "killerId": 2,
                "victimId": 1,
            },
            # killerId 0: a tower or minions finished them off.
            {
                "type": "CHAMPION_KILL",
                "timestamp": 99_000,
                "killerId": 0,
                "victimId": 2,
            },
        ]

        data = team_gold(MATCH, timeline_with_events(events))

        self.assertEqual(
            data["events"],
            [
                {
                    "t": 95,
                    "team": 100,
                    "kind": "kill",
                    "label": "Miss Fortune killed Ahri",
                },
                {
                    "t": 99,
                    "team": 200,
                    "kind": "kill",
                    "label": "Miss Fortune was executed",
                },
            ],
        )

    def test_objectives_and_buildings(self):
        events = [
            {
                "type": "ELITE_MONSTER_KILL",
                "timestamp": 101_000,
                "killerTeamId": 200,
                "monsterType": "DRAGON",
                "monsterSubType": "FIRE_DRAGON",
            },
            {
                "type": "ELITE_MONSTER_KILL",
                "timestamp": 102_000,
                "killerTeamId": 100,
                "monsterType": "DRAGON",
                "monsterSubType": "ELDER_DRAGON",
            },
            {
                "type": "ELITE_MONSTER_KILL",
                "timestamp": 103_000,
                "killerTeamId": 100,
                "monsterType": "BARON_NASHOR",
            },
            # teamId is the team that lost the building.
            {
                "type": "BUILDING_KILL",
                "timestamp": 104_000,
                "teamId": 200,
                "buildingType": "TOWER_BUILDING",
                "laneType": "MID_LANE",
                "towerType": "OUTER_TURRET",
            },
            {
                "type": "BUILDING_KILL",
                "timestamp": 105_000,
                "teamId": 100,
                "buildingType": "INHIBITOR_BUILDING",
                "laneType": "BOT_LANE",
            },
            {"type": "ITEM_PURCHASED", "timestamp": 106_000, "participantId": 2},
            {"type": "TURRET_PLATE_DESTROYED", "timestamp": 107_000, "teamId": 100},
        ]

        data = team_gold(MATCH, timeline_with_events(events))

        self.assertEqual(
            [(e["team"], e["kind"], e["label"]) for e in data["events"]],
            [
                (200, "dragon", "Infernal Drake"),
                (100, "elder", "Elder Dragon"),
                (100, "baron", "Baron Nashor"),
                (100, "tower", "Mid outer tower"),
                (200, "inhibitor", "Bot inhibitor"),
            ],
        )


class GoldGraphTests(unittest.TestCase):
    def setUp(self):
        events = [
            {"type": "CHAMPION_KILL", "timestamp": 95_000, "killerId": 2, "victimId": 1}
        ]
        self.data = team_gold(MATCH, timeline_with_events(events))

    def test_from_the_players_side(self):
        graph = gold_graph(self.data, 100)

        self.assertEqual(
            graph["points"][3], {"t": 180, "ally": 1550, "enemy": 1400, "diff": 150}
        )
        self.assertEqual(graph["events"][0]["side"], "ally")

    def test_from_the_other_side(self):
        graph = gold_graph(self.data, 200)

        self.assertEqual(graph["points"][3]["diff"], -150)
        self.assertEqual(graph["events"][0]["side"], "enemy")


if __name__ == "__main__":
    unittest.main()
