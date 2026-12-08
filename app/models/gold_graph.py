"""Team gold through a game, and the kills and objectives that moved it.

Riot's timeline has a frame every minute (plus one at the end of the game)
with each player's total gold; summing a team's five gives the team's gold.
Kills, epic monsters and buildings come from the timeline's events, to the
second.
"""

from app.models.match_summary import champion_display_name

MONSTERS = {
    "DRAGON": "dragon",
    "BARON_NASHOR": "baron",
    "RIFTHERALD": "herald",
    "HORDE": "grubs",
    "ATAKHAN": "atakhan",
}
MONSTER_LABELS = {
    "baron": "Baron Nashor",
    "herald": "Rift Herald",
    "grubs": "Voidgrub",
    "atakhan": "Atakhan",
}
DRAGON_LABELS = {
    "AIR_DRAGON": "Cloud Drake",
    "FIRE_DRAGON": "Infernal Drake",
    "EARTH_DRAGON": "Mountain Drake",
    "WATER_DRAGON": "Ocean Drake",
    "HEXTECH_DRAGON": "Hextech Drake",
    "CHEMTECH_DRAGON": "Chemtech Drake",
    "ELDER_DRAGON": "Elder Dragon",
}
LANES = {"TOP_LANE": "Top", "MID_LANE": "Mid", "BOT_LANE": "Bot"}
TOWERS = {
    "OUTER_TURRET": "outer tower",
    "INNER_TURRET": "inner tower",
    "BASE_TURRET": "inhibitor tower",
    "NEXUS_TURRET": "Nexus tower",
}
TEAMS = (100, 200)


def _participants(match: dict) -> dict[int, dict]:
    """participantId (the key timeline frames and events use) -> participant."""
    participants = (match.get("info") or {}).get("participants", [])
    return {
        p.get("participantId") or index: p
        for index, p in enumerate(participants, start=1)
    }


def _other(team: int | None) -> int | None:
    return {100: 200, 200: 100}.get(team)


def _champion(participant: dict | None) -> str:
    if not participant:
        return "Unknown"
    return champion_display_name(participant.get("championName", "")) or "Unknown"


def _event(event: dict, players: dict[int, dict]) -> dict | None:
    """{"t": seconds, "team": team that gained, "kind", "label"}, or None for
    events the graph doesn't show."""
    kind = event.get("type")
    seconds = round(event.get("timestamp", 0) / 1000)
    if kind == "CHAMPION_KILL":
        killer = players.get(event.get("killerId"))
        victim = players.get(event.get("victimId"))
        # killerId 0: executed by a tower or minions; the other team gains.
        team = killer.get("teamId") if killer else _other((victim or {}).get("teamId"))
        label = (
            f"{_champion(killer)} killed {_champion(victim)}"
            if killer
            else f"{_champion(victim)} was executed"
        )
        return {"t": seconds, "team": team, "kind": "kill", "label": label}
    if kind == "ELITE_MONSTER_KILL":
        monster = MONSTERS.get(event.get("monsterType"))
        if monster is None:
            return None
        if monster == "dragon":
            sub = event.get("monsterSubType")
            label = DRAGON_LABELS.get(sub, "Dragon")
            if sub == "ELDER_DRAGON":
                monster = "elder"
        else:
            label = MONSTER_LABELS[monster]
        team = event.get("killerTeamId")
        return {"t": seconds, "team": team, "kind": monster, "label": label}
    if kind == "BUILDING_KILL":
        # teamId is the team that lost the building.
        team = _other(event.get("teamId"))
        lane = LANES.get(event.get("laneType"), "")
        if event.get("buildingType") == "INHIBITOR_BUILDING":
            label = f"{lane} inhibitor".strip().capitalize()
            return {"t": seconds, "team": team, "kind": "inhibitor", "label": label}
        tower = TOWERS.get(event.get("towerType"), "tower")
        label = f"{lane} {tower}".strip() if tower != "Nexus tower" else tower
        return {
            "t": seconds,
            "team": team,
            "kind": "tower",
            "label": label[0].upper() + label[1:],
        }
    return None


def death_times(match: dict, timeline: dict) -> dict[str, list[int]]:
    """puuid -> the seconds at which that player died."""
    players = _participants(match)
    deaths: dict[str, list[int]] = {
        p.get("puuid"): [] for p in players.values() if p.get("puuid")
    }
    for frame in (timeline.get("info") or {}).get("frames", []):
        for event in frame.get("events", []):
            if event.get("type") != "CHAMPION_KILL":
                continue
            victim = players.get(event.get("victimId")) or {}
            if victim.get("puuid") in deaths:
                deaths[victim["puuid"]].append(round(event.get("timestamp", 0) / 1000))
    return deaths


def team_gold(match: dict, timeline: dict) -> dict:
    """{"points": [{"t": seconds, "100": gold, "200": gold}, ...],
    "events": [{"t", "team", "kind", "label"}, ...]} for the whole match,
    from neither team's side."""
    players = _participants(match)
    team_of = {str(pid): p.get("teamId") for pid, p in players.items()}
    points = []
    events = []
    for frame in (timeline.get("info") or {}).get("frames", []):
        totals = dict.fromkeys(TEAMS, 0)
        for pid, stats in frame.get("participantFrames", {}).items():
            team = team_of.get(str(pid))
            if team in totals:
                totals[team] += stats.get("totalGold", 0)
        point = {"t": round(frame.get("timestamp", 0) / 1000)}
        point.update({str(team): gold for team, gold in totals.items()})
        points.append(point)
        for event in frame.get("events", []):
            item = _event(event, players)
            if item is not None and item["team"] in TEAMS:
                events.append(item)
    events.sort(key=lambda item: item["t"])
    return {"points": points, "events": events}


def gold_graph(data: dict, team: int) -> dict:
    """team_gold() from one team's side: diff is that team minus the other,
    and each event is "ally" or "enemy"."""
    enemy = str(_other(team))
    points = [
        {
            "t": point["t"],
            "ally": point.get(str(team), 0),
            "enemy": point.get(enemy, 0),
            "diff": point.get(str(team), 0) - point.get(enemy, 0),
        }
        for point in data.get("points", [])
    ]
    events = [
        {
            "t": event["t"],
            "side": "ally" if event["team"] == team else "enemy",
            "kind": event["kind"],
            "label": event["label"],
        }
        for event in data.get("events", [])
    ]
    return {"points": points, "events": events}
