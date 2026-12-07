"""JSON API for Match-V5 match history, used by the Lookups page."""

from flask import Blueprint, current_app, jsonify, request

from app.services.match_store import (
    SYNC_COUNT,
    MatchStore,
    sync_matches,
    timeline_frames,
    write_stats_file,
)
from app.services.riot_api import PUUID_PATTERN, RiotAPIError

matches_api = Blueprint("matches_api", __name__, url_prefix="/api/matches")


def _store() -> MatchStore:
    return current_app.extensions["match_store"]


def _riot_settings() -> tuple[str, str]:
    api_key = current_app.config["RIOT_API_KEY"]
    if not api_key:
        raise RiotAPIError(503, "RIOT_API_KEY is not configured.")
    return api_key, current_app.config["RIOT_REGION"]


def _check_puuid(puuid: str) -> str:
    if not PUUID_PATTERN.match(puuid or ""):
        raise RiotAPIError(400, "Invalid PUUID.")
    return puuid


def _history(puuid: str, **extra) -> dict:
    history = _store().history(puuid)
    # Older games stay saved, but only the newest SYNC_COUNT are shown and
    # counted in the record.
    recent = history["matches"][:SYNC_COUNT]
    played = [match for match in recent if not match.get("remake")]
    wins = sum(1 for match in played if match.get("win"))
    return {
        "puuid": puuid,
        "synced_at": history["synced_at"],
        "saved_count": len(history["matches"]),
        "wins": wins,
        "losses": len(played) - wins,
        "matches": recent,
        **extra,
    }


@matches_api.errorhandler(RiotAPIError)
def _riot_error(error: RiotAPIError):
    return jsonify(error=str(error)), error.status_code


@matches_api.get("/by-puuid/<string:puuid>")
def saved_matches(puuid: str):
    """Saved history only; does not call Riot."""
    return jsonify(_history(_check_puuid(puuid)))


@matches_api.post("/by-puuid/<string:puuid>/sync")
def sync(puuid: str):
    """Fetch games played since the newest saved one (up to SYNC_COUNT)."""
    api_key, region = _riot_settings()
    result = sync_matches(_store(), _check_puuid(puuid), api_key, region)
    _write_stats_file()
    return jsonify(_history(puuid, sync=result))


def _write_stats_file() -> None:
    """Rewrite the stats file for every followed account with a PUUID."""
    accounts = current_app.extensions["account_store"].list()
    players = [(a.riot_id, a.puuid) for a in accounts if a.following and a.puuid]
    write_stats_file(_store(), players)


@matches_api.get("/<string:match_id>")
def match_details(match_id: str):
    api_key, region = _riot_settings()
    return jsonify(_store().match(match_id, api_key, region))


@matches_api.get("/<string:match_id>/timeline")
def match_timeline(match_id: str):
    api_key, region = _riot_settings()
    puuid = _check_puuid(request.args.get("puuid", ""))
    frames = timeline_frames(_store(), match_id, puuid, api_key, region)
    return jsonify(match_id=match_id, frames=frames)
