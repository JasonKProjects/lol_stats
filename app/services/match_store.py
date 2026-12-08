"""Saved match history per player, synced from Match-V5.

Everything lives in Flask's instance folder (Git-ignored):

    match_history.json      per PUUID: last sync time and Solo/Duo summaries
    matches/<id>.json       full Match-V5 match details
    timelines/<id>.json     Match-V5 timelines, saved only when viewed
    stats_at_15.json        per player, newest 20 games: 15-minute lane stats
                            and end-of-game team totals

Finished matches never change, so a match or timeline is fetched from Riot at
most once.
"""

import json
import os
import threading
import time
from dataclasses import asdict, fields
from datetime import datetime
from pathlib import Path

from app.models import (
    MatchSummary,
    TeamTotals,
    lane_frames,
    lane_stats,
    team_comps,
    team_totals,
)
from app.models.game_tags import TAGS_VERSION, early_deficit, player_tags
from app.models.gold_graph import death_times, gold_graph, team_gold
from app.models.match_summary import QUEUE_NAMES, RANKED_SOLO_DUO, STATS_MINUTE
from app.services.riot_api import (
    MATCH_ID_PATTERN,
    RiotAPIError,
    get_match,
    get_match_ids,
    get_match_timeline,
)

# Ranked Solo/Duo games requested per sync. If a player has played more than
# this since the last sync, the oldest of those games are skipped.
SYNC_COUNT = 20

# Summary field holding a game's lane stats at STATS_MINUTE. None means the
# game ended before then; a missing field means they haven't been computed.
STATS_KEY = f"stats_at_{STATS_MINUTE}"

# Summary field holding end-of-game totals for the player's team and the enemy
# team. Missing means they haven't been computed yet.
TEAM_KEY = "team_totals"

# Summary field holding both team comps: champion and Riot ID per role.
COMPS_KEY = "team_comps"


# Summary field holding the game's MVP, hard carry and leppy tags for the
# player (see app.models.game_tags). Recomputed when TAGS_VERSION changes.
TAGS_KEY = "game_tags"

# Per-match timeline tables, about 10 KB each, so the Lookups Timeline view
# and the Netlify snapshot don't need the 1.4 MB raw timeline:
# {"version", "players": {puuid: {"team", "role", "opponent", "frames",
#  "deaths"}}, "gold": team_gold()}. Files from an older version are rebuilt.
LANE_DIR = "lane_timelines"
LANE_VERSION = 3


def _needs_tags(summary: dict) -> bool:
    return (summary.get(TAGS_KEY) or {}).get("version") != TAGS_VERSION


def _needs_team_totals(summary: dict) -> bool:
    # Missing, or saved before a stat was added to TeamTotals.
    if TEAM_KEY not in summary:
        return True
    totals = summary[TEAM_KEY]
    wanted = {field.name for field in fields(TeamTotals)}
    return totals is not None and set(totals.get("team", {})) != wanted


def _is_solo_duo(match: dict) -> bool:
    # Summaries saved before queue_id was stored only have the queue name.
    if "queue_id" in match:
        return match["queue_id"] == RANKED_SOLO_DUO
    return match.get("queue") == QUEUE_NAMES[RANKED_SOLO_DUO]


def _write_json(path: Path, data, indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(data, indent=indent), encoding="utf-8")
    os.replace(temp_path, path)


class MatchStore:
    def __init__(self, directory: Path | str):
        self.directory = Path(directory)
        self.history_path = self.directory / "match_history.json"
        self.stats_path = self.directory / f"stats_at_{STATS_MINUTE}.json"
        self._lock = threading.Lock()

    # ----- per-player history -----

    def _read_history(self) -> dict:
        if not self.history_path.exists():
            return {}
        try:
            data = json.loads(self.history_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RiotAPIError(
                500, f"Could not read saved matches from {self.history_path.name}."
            ) from error
        return data if isinstance(data, dict) else {}

    def history(self, puuid: str) -> dict:
        """Saved Ranked Solo/Duo games, newest first, and the last sync time."""
        with self._lock:
            entry = self._read_history().get(puuid) or {}
        return {
            "synced_at": entry.get("synced_at"),
            "matches": [m for m in entry.get("matches", []) if _is_solo_duo(m)],
        }

    def save_history(self, puuid: str, matches: list[dict], synced_at: int) -> None:
        matches = sorted(matches, key=lambda m: m.get("created_at", 0), reverse=True)
        with self._lock:
            data = self._read_history()
            data[puuid] = {"synced_at": synced_at, "matches": matches}
            _write_json(self.history_path, data)

    # ----- raw match and timeline files -----

    def _raw_path(self, kind: str, match_id: str) -> Path:
        if not MATCH_ID_PATTERN.match(match_id):
            raise RiotAPIError(400, "Invalid match ID.")
        return self.directory / kind / f"{match_id}.json"

    def _cached(self, kind: str, match_id: str, fetch, save: bool = True) -> dict:
        path = self._raw_path(kind, match_id)
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except OSError, ValueError:
                pass  # Corrupt cache file; fetch it again.
        data = fetch()
        if save:
            _write_json(path, data)
        return data

    def match(self, match_id: str, api_key: str, region: str) -> dict:
        return self._cached(
            "matches", match_id, lambda: get_match(match_id, api_key, region)
        )

    def timeline(
        self, match_id: str, api_key: str, region: str, save: bool = True
    ) -> dict:
        """A timeline, from disk if saved. Timelines are over 1 MB, so the sync
        reads them for stats with save=False and only viewed ones are kept."""
        return self._cached(
            "timelines",
            match_id,
            lambda: get_match_timeline(match_id, api_key, region),
            save=save,
        )

    # ----- compact lane timelines -----

    def saved_lane_timelines(self, match_id: str) -> dict | None:
        path = self._raw_path(LANE_DIR, match_id)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return None
        if not isinstance(data, dict) or data.get("version") != LANE_VERSION:
            return None
        return data

    def save_lane_timelines(self, match_id: str, match: dict, timeline: dict) -> dict:
        data = _lane_timelines(match, timeline)
        _write_json(self._raw_path(LANE_DIR, match_id), data)
        return data

    def lane_timelines(
        self, match_id: str, api_key: str, region: str, fetch: bool = True
    ) -> dict | None:
        """The match's timeline tables (see LANE_DIR). Built from a saved
        raw timeline when there is one, otherwise from Riot (unless fetch is
        False, which returns None instead)."""
        saved = self.saved_lane_timelines(match_id)
        if saved is not None:
            return saved
        if not fetch and not self._raw_path("timelines", match_id).exists():
            return None
        match = self.match(match_id, api_key, region)
        timeline = self.timeline(match_id, api_key, region, save=False)
        return self.save_lane_timelines(match_id, match, timeline)


def _lane_timelines(match: dict, timeline: dict) -> dict:
    deaths = death_times(match, timeline)
    players = {}
    for participant in match.get("info", {}).get("participants", []):
        puuid = participant.get("puuid")
        result = lane_frames(match, timeline, puuid) if puuid else None
        if result is not None:
            opponent, frames = result
            players[puuid] = {
                "team": participant.get("teamId"),
                "role": participant.get("teamPosition") or None,
                "opponent": opponent,
                "frames": [asdict(frame) for frame in frames],
                "deaths": deaths.get(puuid, []),
            }
    return {
        "version": LANE_VERSION,
        "players": players,
        "gold": team_gold(match, timeline),
    }


def player_timeline(tables: dict | None, puuid: str) -> dict | None:
    """One player's view of a match's timeline tables: {"opponent", "frames",
    "gold_graph"}, or None if they aren't in it."""
    player = ((tables or {}).get("players") or {}).get(puuid)
    if player is None:
        return None
    return {
        "opponent": player["opponent"],
        "frames": player["frames"],
        "gold_graph": gold_graph(tables["gold"], player["team"]),
    }


def sync_matches(store: MatchStore, puuid: str, api_key: str, region: str) -> dict:
    """Fetch up to SYNC_COUNT Ranked Solo/Duo games since the newest saved one.

    The cursor is the newest saved game's creation time rather than the time
    of the last sync, so a game that was still in progress during a sync is
    picked up by the next one.

    Returns {"new": count, "may_have_gap": bool, "error": message or None}.
    """
    saved = store.history(puuid)["matches"]
    saved_ids = {match["match_id"] for match in saved}
    # With fewer than SYNC_COUNT saved, ask for the newest SYNC_COUNT outright
    # (already-saved IDs are skipped) so the history fills up.
    start_time = (
        saved[0]["created_at"] // 1000 + 1 if len(saved) >= SYNC_COUNT else None
    )

    match_ids = get_match_ids(
        puuid,
        api_key,
        region,
        count=SYNC_COUNT,
        start_time=start_time,
        queue=RANKED_SOLO_DUO,
    )
    new_ids = [match_id for match_id in match_ids if match_id not in saved_ids]

    added: list[dict] = []
    error_message = None
    # Oldest first: if Riot fails partway, every saved game is older than the
    # unsaved ones, so the next sync's cursor still reaches them.
    for match_id in reversed(new_ids):
        try:
            match = store.match(match_id, api_key, region)
        except RiotAPIError as error:
            if error.status_code == 404:
                continue
            error_message = str(error)
            break
        summary = MatchSummary.from_match(match, puuid)
        if summary is not None and summary.queue_id == RANKED_SOLO_DUO:
            added.append(asdict(summary))

    matches = sorted(added + saved, key=lambda m: m.get("created_at", 0), reverse=True)
    if error_message is None:
        error_message = _add_game_stats(
            store, matches[:SYNC_COUNT], puuid, api_key, region
        )

    store.save_history(puuid, matches, int(time.time()))
    return {
        "new": len(added),
        # A full page that doesn't reach the newest saved game means older new
        # games may exist between the two.
        "may_have_gap": bool(saved)
        and len(match_ids) == SYNC_COUNT
        and saved[0]["match_id"] not in match_ids,
        "error": error_message,
    }


def _add_game_stats(
    store: MatchStore, matches: list[dict], puuid: str, api_key: str, region: str
) -> str | None:
    """Fill in TEAM_KEY, COMPS_KEY, TAGS_KEY and STATS_KEY on summaries that
    need them.

    Team totals, comps and tags come from the saved match details; lane
    stats need one timeline request per game. Returns an error message if Riot
    fails partway.
    """
    for summary in matches:
        if (
            not _needs_team_totals(summary)
            and not _needs_tags(summary)
            and STATS_KEY in summary
            and COMPS_KEY in summary
        ):
            continue
        match_id = summary["match_id"]
        try:
            match = store.match(match_id, api_key, region)
            if _needs_team_totals(summary):
                totals = team_totals(match, puuid)
                summary[TEAM_KEY] = (
                    {"team": asdict(totals[0]), "enemy": asdict(totals[1])}
                    if totals
                    else None
                )
            if COMPS_KEY not in summary:
                summary[COMPS_KEY] = team_comps(match, puuid)
            if STATS_KEY not in summary:
                timeline = store.timeline(match_id, api_key, region, save=False)
                store.save_lane_timelines(match_id, match, timeline)
                stats = lane_stats(match, timeline, puuid)
                summary[STATS_KEY] = asdict(stats) if stats else None
            if _needs_tags(summary):
                # The early-game Leppy check reads the timeline tables, which
                # the lane stats above have just saved for new games.
                tables = store.lane_timelines(match_id, api_key, region)
                summary[TAGS_KEY] = player_tags(
                    match, puuid, early_deficit(tables, puuid)
                )
        except RiotAPIError as error:
            if error.status_code == 404:
                summary.setdefault(TEAM_KEY, None)
                summary.setdefault(COMPS_KEY, None)
                summary[STATS_KEY] = None
                continue
            return str(error)
    return None


def _result(summary: dict) -> str:
    if summary.get("remake"):
        return "Remake"
    return "Win" if summary.get("win") else "Loss"


def _tag_fields(summary: dict) -> dict:
    tags = summary.get(TAGS_KEY) or {}
    return {
        "tags": tags.get("tags", []),
        "leppy_reason": tags.get("leppy_reason"),
        "mvp": tags.get("mvp"),
        "impact": tags.get("impact"),
        "lane_score": tags.get("lane_score"),
    }


def write_stats_file(store: MatchStore, players: list[tuple[str, str]]) -> Path:
    """Write stats for each player's newest SYNC_COUNT games.

    players is a list of (riot_id, puuid). The file is rewritten in full, so
    it always matches the saved history:

        {"minute": 15, "players": {"name#tag": [game, ...]}}

    Each game, newest first, has match_id, played, duration_seconds,
    champion, position and result; the player's lane stats at STATS_MINUTE
    (opponent, gold, opponent_gold, gold_diff, damage_dealt, damage_taken);
    "team" and "enemy" end-of-game totals (cs, gold, physical_damage, magic_damage,
    true_damage, heal_and_shield); and "diff", team minus enemy for each of
    those, so positive means the player's team had more. "tags" lists "MVP",
    "Hard carry" or "Leppy"; "leppy_reason" is "game" (the team won without
    them) or "early" (far behind at 15 minutes); "mvp" is the winning team's
    MVP (riot_id and champion, wins only); "impact" and "lane_score" are the
    scores behind the tags (see app.models.game_tags). Games that ended before
    STATS_MINUTE, or whose stats haven't been computed yet, are left out.
    gold_diff is null if no lane opponent was found.
    """
    data = {"minute": STATS_MINUTE, "players": {}}
    for riot_id, puuid in players:
        games = []
        for summary in store.history(puuid)["matches"][:SYNC_COUNT]:
            stats = summary.get(STATS_KEY)
            totals = summary.get(TEAM_KEY)
            if not stats or not totals:
                continue
            played = datetime.fromtimestamp(summary["created_at"] / 1000)
            games.append(
                {
                    "match_id": summary["match_id"],
                    "played": played.isoformat(timespec="minutes"),
                    "duration_seconds": summary.get("duration_seconds"),
                    "champion": summary.get("champion"),
                    "position": summary.get("position"),
                    "result": _result(summary),
                    **{k: v for k, v in stats.items() if k != "minute"},
                    "team": totals["team"],
                    "enemy": totals["enemy"],
                    # Positive: the player's team had more.
                    "diff": {
                        stat: value - totals["enemy"].get(stat, 0)
                        for stat, value in totals["team"].items()
                    },
                    **_tag_fields(summary),
                }
            )
        data["players"][riot_id] = games
    _write_json(store.stats_path, data, indent=2)
    return store.stats_path


def timeline_frames(
    store: MatchStore, match_id: str, puuid: str, api_key: str, region: str
) -> dict:
    """{"opponent": lane opponent's champion or None, "frames": [...],
    "gold_graph": {"points", "events"}} from the player's side.

    Match details give each player's role, which finds the lane opponent.
    """
    entry = player_timeline(store.lane_timelines(match_id, api_key, region), puuid)
    if entry is None:
        raise RiotAPIError(404, "That player is not in this match.")
    return entry
