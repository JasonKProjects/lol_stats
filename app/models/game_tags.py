"""MVP, hard carry and leppy tags for one game, from Match-V5 match details.

Each player gets two scores:

- impact: their share of the team's output, compared with what is typical
  for their role. 1.0 is typical; 1.5 is 50% more than typical. The stats
  are kill participation, damage to champions, gold, damage soaked (taken
  plus mitigated), damage to objectives, vision score and deaths (fewer is
  better). Kill participation counts most for junglers and supports, then
  mid, then bot, and least for top. Junglers need less damage in short games.
- lane_score: their edge over the enemy in the same role across similar
  stats, from -10 to +10. 0 is even.

Tags, only for games of at least 15 minutes and only on the winning team:

- MVP: the highest impact on the winning team.
- Hard carry: the MVP, with impact of at least HARD_CARRY_MIN_IMPACT while
  the other four average HARD_CARRY_REST_MAX or less. Both are compared at
  two decimals, as shown on the page, so an impact shown as 1.30 counts.
- Leppy: on the winning team but far below what's normal for their role on
  a win, on both impact and lane score (LEPPY_IMPACT_SDS and LEPPY_LANE_SDS
  standard deviations below the role's average): the team won without them.
  Measured per role because supports' scores vary less than other roles',
  so a single cutoff would never catch a bad support game.
  A player is also Leppy if their team won but they lost their lane badly
  by 15 minutes, even if they caught up later (see early_deficit). This
  needs the timeline, so it is only checked for tracked players.
"""

from dataclasses import dataclass
from statistics import mean

from app.models.match_summary import champion_display_name

# Bump when the scoring or thresholds change, so saved tags are recomputed.
TAGS_VERSION = 5

MIN_GAME_SECONDS = 15 * 60
ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")

HARD_CARRY_MIN_IMPACT = 1.3
HARD_CARRY_REST_MAX = 0.92
LEPPY_IMPACT_SDS = 1.75
LEPPY_LANE_SDS = 1.25

# Early-game Leppy, at 15 minutes. EARLY_SCALE is what a clearly lost lane
# looks like per role, (gold behind, XP behind): about the worst 10% of
# players on winning teams in 120 saved games (December 2026). Bot and
# support are measured as a duo against the enemy duo, because kills in that
# lane can land on either player (an enemy mage support can out-gold a
# support whose duo still won the lane).
EARLY_MINUTE = 15
EARLY_SCALE = {
    "TOP": (2000, 2000),
    "JUNGLE": (1100, 1000),
    "MIDDLE": (1300, 1250),
    "BOTTOM": (2600, 1250),
    "UTILITY": (2600, 1250),
}
DUO_PARTNER = {"BOTTOM": "UTILITY", "UTILITY": "BOTTOM"}
# Each death before 15 minutes beyond the usual two adds this much.
EARLY_USUAL_DEATHS = 2
EARLY_DEATH_POINTS = 0.4
# A duo player's share of the duo's deaths scales their score: half is 1x,
# all of them 1.5x (capped), a quarter 0.5x (floored).
DUO_SHARE_LIMITS = (0.5, 1.5)
# Score that makes a player Leppy; they must also be behind in both gold and
# XP. Tags about 1 in 8 non-MVP winners.
EARLY_LEPPY_SCORE = 2.25

# Impact and lane score of players on winning teams, by role: (impact mean,
# impact standard deviation, lane mean, lane standard deviation). Measured on
# the same saved games as TYPICAL_SHARE.
WIN_SPREAD = {
    "TOP": (1.01, 0.192, 1.275, 1.747),
    "JUNGLE": (1.061, 0.186, 1.767, 1.606),
    "MIDDLE": (0.998, 0.184, 1.202, 1.545),
    "BOTTOM": (1.031, 0.196, 1.48, 1.475),
    "UTILITY": (1.014, 0.141, 1.311, 1.371),
}

# Typical share of the team's total for each role, measured on 280 saved
# Ranked Solo/Duo teams (games of 15 minutes or more) in December 2026.
TYPICAL_SHARE = {
    "TOP": {
        "kp": 0.368,
        "damage": 0.2353,
        "gold": 0.2006,
        "soak": 0.2704,
        "objectives": 0.1905,
        "vision": 0.1324,
        "deaths": 0.2084,
    },
    "JUNGLE": {
        "kp": 0.5204,
        "damage": 0.1869,
        "gold": 0.2197,
        "soak": 0.24,
        "objectives": 0.4077,
        "vision": 0.1632,
        "deaths": 0.1698,
    },
    "MIDDLE": {
        "kp": 0.4501,
        "damage": 0.2318,
        "gold": 0.204,
        "soak": 0.1721,
        "objectives": 0.1598,
        "vision": 0.1215,
        "deaths": 0.1925,
    },
    "BOTTOM": {
        "kp": 0.4987,
        "damage": 0.2429,
        "gold": 0.2299,
        "soak": 0.1457,
        "objectives": 0.1986,
        "vision": 0.1153,
        "deaths": 0.2196,
    },
    "UTILITY": {
        "kp": 0.5517,
        "damage": 0.1031,
        "gold": 0.1457,
        "soak": 0.1719,
        "objectives": 0.0434,
        "vision": 0.4676,
        "deaths": 0.2097,
    },
}

# Kill participation weight: jungle and support most, then mid, then bot,
# top least.
KP_WEIGHT = {"JUNGLE": 3.0, "UTILITY": 3.0, "MIDDLE": 2.0, "BOTTOM": 1.5, "TOP": 1.0}
WEIGHTS = {"gold": 1.5, "soak": 1.0, "objectives": 1.0, "vision": 1.0, "deaths": 1.5}

SHARE_STATS = {
    "damage": lambda p: p.get("totalDamageDealtToChampions", 0),
    "gold": lambda p: p.get("goldEarned", 0),
    "soak": lambda p: p.get("totalDamageTaken", 0) + p.get("damageSelfMitigated", 0),
    "objectives": lambda p: p.get("damageDealtToObjectives", 0),
    "vision": lambda p: p.get("visionScore", 0),
}

# Lane score: (weight, stat, higher is better).
LANE_STATS = (
    (2.0, lambda p: p.get("goldEarned", 0), True),
    (2.0, lambda p: p.get("totalDamageDealtToChampions", 0), True),
    (1.5, lambda p: p.get("kills", 0) + p.get("assists", 0), True),
    (1.5, lambda p: p.get("deaths", 0), False),
    (
        1.0,
        lambda p: p.get("totalMinionsKilled", 0) + p.get("neutralMinionsKilled", 0),
        True,
    ),
    (1.0, lambda p: p.get("visionScore", 0), True),
    (1.0, lambda p: p.get("damageDealtToObjectives", 0), True),
    (
        0.5,
        lambda p: p.get("totalDamageTaken", 0) + p.get("damageSelfMitigated", 0),
        True,
    ),
)


def _damage_weight(role: str, minutes: float) -> float:
    # Junglers need less damage in short games: 1.0 up to 20 minutes,
    # rising to the usual 2.0 at 30.
    if role != "JUNGLE":
        return 2.0
    return 1.0 + min(max((minutes - 20) / 10, 0.0), 1.0)


def _shares(player: dict, team: list[dict]) -> dict:
    shares = {}
    for name, get in SHARE_STATS.items():
        total = sum(get(p) for p in team)
        shares[name] = get(player) / total if total else 0.2
    kills = sum(p.get("kills", 0) for p in team)
    deaths = sum(p.get("deaths", 0) for p in team)
    shares["kp"] = (
        (player.get("kills", 0) + player.get("assists", 0)) / kills if kills else 0.0
    )
    shares["deaths"] = player.get("deaths", 0) / deaths if deaths else 0.2
    return shares


def impact(player: dict, team: list[dict], minutes: float) -> float:
    role = player["teamPosition"]
    typical = TYPICAL_SHARE[role]
    shares = _shares(player, team)
    weights = dict(WEIGHTS, kp=KP_WEIGHT[role], damage=_damage_weight(role, minutes))
    total = 0.0
    for name in (*SHARE_STATS, "kp"):
        total += weights[name] * min(shares[name] / typical[name], 3.0)
    total += weights["deaths"] * min(
        typical["deaths"] / max(shares["deaths"], 0.05), 2.0
    )
    return total / sum(weights.values())


def lane_score(player: dict, opponent: dict) -> float:
    total = 0.0
    for weight, get, higher_is_better in LANE_STATS:
        mine, theirs = get(player), get(opponent)
        edge = 0.0 if mine + theirs == 0 else (mine - theirs) / (mine + theirs)
        total += weight * (edge if higher_is_better else -edge)
    return 10 * total / sum(weight for weight, _, _ in LANE_STATS)


@dataclass
class PlayerRating:
    puuid: str
    riot_id: str
    champion: str
    role: str
    win: bool
    impact: float
    lane_score: float


def rate_game(match: dict) -> list[PlayerRating] | None:
    """Ratings for all ten players, or None if the game is under 15 minutes
    or a player has no role (so there is no lane opponent to compare)."""
    info = match.get("info") or {}
    participants = info.get("participants", [])
    if info.get("gameDuration", 0) < MIN_GAME_SECONDS or len(participants) != 10:
        return None
    if any(p.get("teamPosition") not in ROLES for p in participants):
        return None
    minutes = info["gameDuration"] / 60

    ratings = []
    for player in participants:
        team = [p for p in participants if p.get("teamId") == player.get("teamId")]
        opponent = next(
            (
                p
                for p in participants
                if p.get("teamId") != player.get("teamId")
                and p.get("teamPosition") == player["teamPosition"]
            ),
            None,
        )
        if opponent is None:
            return None
        name = player.get("riotIdGameName") or player.get("summonerName") or "?"
        tag = player.get("riotIdTagline")
        ratings.append(
            PlayerRating(
                puuid=player.get("puuid", ""),
                riot_id=f"{name}#{tag}" if tag else name,
                champion=champion_display_name(player.get("championName", "")),
                role=player["teamPosition"].title(),
                win=bool(player.get("win")),
                impact=impact(player, team, minutes),
                lane_score=lane_score(player, opponent),
            )
        )
    return ratings


def _is_leppy(rating: PlayerRating) -> bool:
    impact_mean, impact_sd, lane_mean, lane_sd = WIN_SPREAD[rating.role.upper()]
    return (
        rating.impact <= impact_mean - LEPPY_IMPACT_SDS * impact_sd
        and rating.lane_score <= lane_mean - LEPPY_LANE_SDS * lane_sd
    )


def game_tags(match: dict) -> dict:
    """{"mvp": rating or None, "hard_carry": rating or None, "leppy": [ratings],
    "ratings": [all ten]}. Empty when the game doesn't qualify."""
    ratings = rate_game(match)
    if not ratings:
        return {"mvp": None, "hard_carry": None, "leppy": [], "ratings": []}
    winners = sorted((r for r in ratings if r.win), key=lambda r: -r.impact)
    if not winners:
        return {"mvp": None, "hard_carry": None, "leppy": [], "ratings": ratings}
    mvp, rest = winners[0], winners[1:]
    hard_carry = (
        mvp
        if round(mvp.impact, 2) >= HARD_CARRY_MIN_IMPACT
        and rest
        and round(mean(r.impact for r in rest), 2) <= HARD_CARRY_REST_MAX
        else None
    )
    leppy = [r for r in rest if _is_leppy(r)]
    return {"mvp": mvp, "hard_carry": hard_carry, "leppy": leppy, "ratings": ratings}


def _frame_at(frames: list[dict], minute: int) -> dict | None:
    return next((frame for frame in frames if frame["minute"] >= minute), None)


def early_deficit(tables: dict | None, puuid: str) -> dict | None:
    """How badly a player's lane went by EARLY_MINUTE, from the match's
    timeline tables (match_store's lane timelines):

    {"score", "gold_behind", "xp_behind", "deaths", "duo", "duo_deaths"}

    gold_behind and xp_behind are against the lane opponent, or for bot and
    support the duo's combined numbers against the enemy duo (negative when
    ahead). deaths counts the player's own deaths before EARLY_MINUTE;
    duo_deaths the duo's, or None outside bot lane. score adds gold and XP
    behind, each divided by the role's EARLY_SCALE, and EARLY_DEATH_POINTS
    per death beyond EARLY_USUAL_DEATHS; for bot and support all of it is
    scaled by the player's share of the duo's deaths. None if the game has
    no lane opponent or ended before EARLY_MINUTE.
    """
    players = (tables or {}).get("players") or {}
    me = players.get(puuid)
    role = (me or {}).get("role")
    if role not in EARLY_SCALE:
        return None
    frame = _frame_at(me["frames"], EARLY_MINUTE)
    if frame is None or frame.get("gold_diff") is None:
        return None
    cutoff = EARLY_MINUTE * 60
    deaths = sum(1 for t in me.get("deaths", []) if t < cutoff)
    gold, xp = frame["gold_diff"], frame["xp_diff"]

    weight = 1.0
    duo_deaths = None
    partner = next(
        (
            p
            for p in players.values()
            if p.get("team") == me.get("team")
            and p.get("role") == DUO_PARTNER.get(role)
        ),
        None,
    )
    partner_frame = _frame_at(partner["frames"], EARLY_MINUTE) if partner else None
    if partner_frame and partner_frame.get("gold_diff") is not None:
        gold += partner_frame["gold_diff"]
        xp += partner_frame["xp_diff"]
        duo_deaths = deaths + sum(1 for t in partner.get("deaths", []) if t < cutoff)
        share = deaths / duo_deaths if duo_deaths else 0.5
        low, high = DUO_SHARE_LIMITS
        weight = min(high, max(low, share / 0.5))

    gold_scale, xp_scale = EARLY_SCALE[role]
    score = weight * (
        max(0, -gold) / gold_scale
        + max(0, -xp) / xp_scale
        + EARLY_DEATH_POINTS * max(0, deaths - EARLY_USUAL_DEATHS)
    )
    return {
        "score": round(score, 2),
        "gold_behind": -gold,
        "xp_behind": -xp,
        "deaths": deaths,
        "duo": duo_deaths is not None,
        "duo_deaths": duo_deaths,
    }


def _early_leppy(early: dict | None) -> bool:
    return bool(
        early
        and early["gold_behind"] > 0
        and early["xp_behind"] > 0
        and early["score"] >= EARLY_LEPPY_SCORE
    )


def player_tags(match: dict, puuid: str, early: dict | None = None) -> dict:
    """What one player's saved summary keeps about the game's tags:

    {"version", "impact", "lane_score", "tags": ["MVP", "Hard carry"] or
    ["Leppy"] or [], "leppy_reason": "early" or "game" or None,
    "mvp": {"riot_id", "champion"} or None, "early": early_deficit() or None}

    early (from early_deficit) adds the early-game Leppy check. impact and
    lane_score are None for games under 15 minutes. mvp is only set on wins
    (the winning team's MVP).
    """
    tags = game_tags(match)
    mine = next((r for r in tags["ratings"] if r.puuid == puuid), None)
    labels = []
    leppy_reason = None
    is_mvp = bool(mine and tags["mvp"] and tags["mvp"].puuid == puuid)
    if is_mvp:
        labels.append("MVP")
    if mine and tags["hard_carry"] and tags["hard_carry"].puuid == puuid:
        labels.append("Hard carry")
    if mine and any(r.puuid == puuid for r in tags["leppy"]):
        leppy_reason = "game"
    elif mine and mine.win and not is_mvp and _early_leppy(early):
        leppy_reason = "early"
    if leppy_reason:
        labels.append("Leppy")
    mvp = tags["mvp"] if mine and mine.win else None
    return {
        "version": TAGS_VERSION,
        "impact": round(mine.impact, 2) if mine else None,
        "lane_score": round(mine.lane_score, 1) if mine else None,
        "tags": labels,
        "leppy_reason": leppy_reason,
        "mvp": {"riot_id": mvp.riot_id, "champion": mvp.champion} if mvp else None,
        "early": early,
    }
