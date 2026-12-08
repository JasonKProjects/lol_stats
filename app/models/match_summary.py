"""One player's view of a Match-V5 match and its timeline."""

import re
from dataclasses import dataclass

RANKED_SOLO_DUO = 420

QUEUE_NAMES = {
    400: "Normal Draft",
    420: "Ranked Solo/Duo",
    430: "Normal Blind",
    440: "Ranked Flex",
    450: "ARAM",
    480: "Swiftplay",
    490: "Quickplay",
    700: "Clash",
    720: "ARAM Clash",
    830: "Co-op vs AI",
    840: "Co-op vs AI",
    850: "Co-op vs AI",
    870: "Co-op vs AI",
    880: "Co-op vs AI",
    890: "Co-op vs AI",
    900: "ARURF",
    1700: "Arena",
    1900: "URF",
}

# Match-V5 uses Data Dragon champion keys; most just need spaces added.
_CHAMPION_NAMES = {
    "Belveth": "Bel'Veth",
    "Chogath": "Cho'Gath",
    "DrMundo": "Dr. Mundo",
    "FiddleSticks": "Fiddlesticks",
    "JarvanIV": "Jarvan IV",
    "Kaisa": "Kai'Sa",
    "Khazix": "Kha'Zix",
    "KogMaw": "Kog'Maw",
    "KSante": "K'Sante",
    "Leblanc": "LeBlanc",
    "MonkeyKing": "Wukong",
    "Nunu": "Nunu & Willump",
    "RekSai": "Rek'Sai",
    "Renata": "Renata Glasc",
    "Velkoz": "Vel'Koz",
}


def champion_display_name(key: str) -> str:
    return _CHAMPION_NAMES.get(key) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key)


def queue_name(queue_id, game_mode: str) -> str:
    return QUEUE_NAMES.get(queue_id) or (game_mode or "Unknown").title()


@dataclass
class MatchSummary:
    match_id: str
    queue_id: int | None
    queue: str
    champion: str
    position: str
    win: bool
    remake: bool
    kills: int
    deaths: int
    assists: int
    cs: int
    gold: int
    damage_to_champions: int
    vision_score: int
    champion_level: int
    duration_seconds: int
    created_at: int

    @classmethod
    def from_match(cls, match: dict, puuid: str) -> "MatchSummary | None":
        """Summarize the match for one player, or None if they aren't in it."""
        info = match.get("info") or {}
        player = next(
            (p for p in info.get("participants", []) if p.get("puuid") == puuid),
            None,
        )
        if player is None:
            return None
        return cls(
            match_id=match.get("metadata", {}).get("matchId", ""),
            queue_id=info.get("queueId"),
            queue=queue_name(info.get("queueId"), info.get("gameMode", "")),
            champion=champion_display_name(player.get("championName", "")),
            position=(player.get("teamPosition") or "").title(),
            win=bool(player.get("win")),
            remake=bool(player.get("gameEndedInEarlySurrender")),
            kills=player.get("kills", 0),
            deaths=player.get("deaths", 0),
            assists=player.get("assists", 0),
            cs=player.get("totalMinionsKilled", 0)
            + player.get("neutralMinionsKilled", 0),
            gold=player.get("goldEarned", 0),
            damage_to_champions=player.get("totalDamageDealtToChampions", 0),
            vision_score=player.get("visionScore", 0),
            champion_level=player.get("champLevel", 0),
            duration_seconds=info.get("gameDuration", 0),
            created_at=info.get("gameCreation", 0),
        )


def _lane_pair(match: dict, puuid: str):
    """(player, lane opponent or None, frame key function) from match details,
    or None if the player isn't in the match. The lane opponent is the enemy
    with the same teamPosition."""
    participants = (match.get("info") or {}).get("participants", [])

    def frame_key(participant: dict) -> str:
        # participantId is the key in timeline frames; it matches list order.
        return str(
            participant.get("participantId") or participants.index(participant) + 1
        )

    player = next((p for p in participants if p.get("puuid") == puuid), None)
    if player is None:
        return None
    position = player.get("teamPosition")
    opponent = next(
        (
            p
            for p in participants
            if position
            and p.get("teamPosition") == position
            and p.get("teamId") != player.get("teamId")
        ),
        None,
    )
    return player, opponent, frame_key


def _opponent_name(opponent: dict | None) -> str | None:
    return champion_display_name(opponent.get("championName", "")) if opponent else None


@dataclass
class TimelineFrame:
    """One minute of the player's game. The *_diff fields are the player
    minus their lane opponent, or None if no opponent was found."""

    minute: int
    gold: int
    cs: int
    level: int
    xp: int
    gold_diff: int | None = None
    cs_diff: int | None = None
    level_diff: int | None = None
    xp_diff: int | None = None


def _frame_values(stats: dict) -> dict:
    return {
        "gold": stats.get("totalGold", 0),
        "cs": stats.get("minionsKilled", 0) + stats.get("jungleMinionsKilled", 0),
        "level": stats.get("level", 0),
        "xp": stats.get("xp", 0),
    }


def lane_frames(
    match: dict, timeline: dict, puuid: str
) -> tuple[str | None, list[TimelineFrame]] | None:
    """Per-minute gold, CS, level and XP for one player, each with its diff
    against the lane opponent. Returns (opponent champion, frames), or None
    if the player isn't in the match."""
    pair = _lane_pair(match, puuid)
    if pair is None:
        return None
    player, opponent, frame_key = pair

    frames = []
    for frame in (timeline.get("info") or {}).get("frames", []):
        participant_frames = frame.get("participantFrames", {})
        stats = participant_frames.get(frame_key(player))
        if not stats:
            continue
        values = _frame_values(stats)
        opponent_stats = (
            participant_frames.get(frame_key(opponent)) if opponent else None
        )
        diffs = {}
        if opponent_stats:
            theirs = _frame_values(opponent_stats)
            diffs = {f"{key}_diff": values[key] - theirs[key] for key in values}
        frames.append(
            TimelineFrame(
                minute=round(frame.get("timestamp", 0) / 60000), **values, **diffs
            )
        )
    return _opponent_name(opponent), frames


# Minute mark for the lane stats logged after each sync.
STATS_MINUTE = 15


@dataclass
class LaneStats:
    """One player's totals at a minute mark, against their lane opponent."""

    minute: int
    opponent: str | None
    gold: int
    opponent_gold: int | None
    gold_diff: int | None
    damage_dealt: int
    damage_taken: int


def lane_stats(
    match: dict, timeline: dict, puuid: str, minute: int = STATS_MINUTE
) -> LaneStats | None:
    """Gold diff, damage dealt to champions and damage taken at `minute`.

    The lane opponent is the enemy with the same teamPosition. Damage taken
    counts every source (champions, minions, monsters, towers). Returns None
    if the player isn't in the match or the game ended before `minute`.
    """
    pair = _lane_pair(match, puuid)
    if pair is None:
        return None
    player, opponent, frame_key = pair

    # Frames come once a minute (timestamp a few ms past each mark), plus a
    # final frame when the game ends.
    frame = next(
        (
            f
            for f in (timeline.get("info") or {}).get("frames", [])
            if f.get("timestamp", 0) >= minute * 60000
        ),
        None,
    )
    if frame is None:
        return None
    frames = frame.get("participantFrames", {})
    stats = frames.get(frame_key(player))
    if not stats:
        return None
    damage = stats.get("damageStats", {})
    gold = stats.get("totalGold", 0)

    opponent_stats = frames.get(frame_key(opponent)) if opponent else None
    opponent_gold = opponent_stats.get("totalGold", 0) if opponent_stats else None
    return LaneStats(
        minute=minute,
        opponent=_opponent_name(opponent),
        gold=gold,
        opponent_gold=opponent_gold,
        gold_diff=gold - opponent_gold if opponent_gold is not None else None,
        damage_dealt=damage.get("totalDamageDoneToChampions", 0),
        damage_taken=damage.get("totalDamageTaken", 0),
    )


@dataclass
class TeamTotals:
    """End-of-game totals for one team, added up over its five players."""

    cs: int
    gold: int
    physical_damage: int
    magic_damage: int
    true_damage: int
    heal_and_shield: int

    @classmethod
    def from_players(cls, players: list[dict]) -> "TeamTotals":
        def total(*fields: str) -> int:
            return sum(p.get(field, 0) for p in players for field in fields)

        return cls(
            cs=total("totalMinionsKilled", "neutralMinionsKilled"),
            gold=total("goldEarned"),
            # Damage to champions only, split by type.
            physical_damage=total("physicalDamageDealtToChampions"),
            magic_damage=total("magicDamageDealtToChampions"),
            true_damage=total("trueDamageDealtToChampions"),
            # totalHeal includes self-healing. Riot only reports shields put
            # on teammates; shields a player puts on themselves aren't counted.
            heal_and_shield=total("totalHeal", "totalDamageShieldedOnTeammates"),
        )


def team_totals(match: dict, puuid: str) -> tuple[TeamTotals, TeamTotals] | None:
    """(player's team, enemy team) totals, or None if the player isn't in it."""
    participants = (match.get("info") or {}).get("participants", [])
    player = next((p for p in participants if p.get("puuid") == puuid), None)
    if player is None:
        return None
    team = [p for p in participants if p.get("teamId") == player.get("teamId")]
    enemy = [p for p in participants if p.get("teamId") != player.get("teamId")]
    return TeamTotals.from_players(team), TeamTotals.from_players(enemy)


COMP_ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")


def _comp_slots(players: list[dict], puuid: str) -> list[dict]:
    """A team's five players in COMP_ROLES order. Anyone without a role (rare
    in ranked, but remakes can leave it blank) fills the first free slot."""
    slots: dict[str, dict] = {}
    unplaced = []
    for player in players:
        role = player.get("teamPosition")
        if role in COMP_ROLES and role not in slots:
            slots[role] = player
        else:
            unplaced.append(player)
    for role in COMP_ROLES:
        if role not in slots and unplaced:
            slots[role] = unplaced.pop(0)
    comp = []
    for role in COMP_ROLES:
        player = slots.get(role)
        if player is None:
            comp.append(None)
            continue
        name, tag = player.get("riotIdGameName"), player.get("riotIdTagline")
        comp.append(
            {
                "champion": champion_display_name(player.get("championName", "")),
                "riot_id": f"{name}#{tag}" if name and tag else None,
                "me": player.get("puuid") == puuid,
            }
        )
    return comp


def team_comps(match: dict, puuid: str) -> dict | None:
    """{"ally": [5 slots], "enemy": [5 slots]}, each slot {"champion",
    "riot_id", "me"} or None, in COMP_ROLES order (top, jungle, mid, bot,
    support). None if the player isn't in the match."""
    participants = (match.get("info") or {}).get("participants", [])
    player = next((p for p in participants if p.get("puuid") == puuid), None)
    if player is None:
        return None
    team = player.get("teamId")
    return {
        "ally": _comp_slots(
            [p for p in participants if p.get("teamId") == team], puuid
        ),
        "enemy": _comp_slots(
            [p for p in participants if p.get("teamId") != team], puuid
        ),
    }
