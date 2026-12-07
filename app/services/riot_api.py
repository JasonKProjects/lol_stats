import json
import re
import threading
import time
from collections import deque
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from app.models import Player

_ROUTING_REGIONS = {"americas", "asia", "europe", "sea"}

# Riot's edge (Cloudflare) rejects urllib's default "Python-urllib/x.y" agent
# with 403 / error code 1010 before the API key is even checked.
USER_AGENT = "lol-stats/0.1"

# Development keys allow 20 requests per second and 100 per 2 minutes. Stay a
# little under both so requests in flight at the window edges don't tip us over.
DEV_KEY_RATE_LIMITS = ((18, 1.0), (95, 120.0))

PUUID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
MATCH_ID_PATTERN = re.compile(r"^[A-Z0-9]{2,6}_\d{1,20}$")


class RiotAPIError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class RateLimiter:
    """Blocks until a call fits under every (max_calls, per_seconds) window.

    Callers queue behind the lock, so a burst of lookups is paced rather than
    rejected by Riot with 429s.
    """

    def __init__(self, limits, clock=time.monotonic, sleep=time.sleep):
        self._limits = limits
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()
        self._longest = max(seconds for _, seconds in limits)

    def acquire(self) -> None:
        with self._lock:
            while True:
                now = self._clock()
                while self._calls and now - self._calls[0] >= self._longest:
                    self._calls.popleft()
                wait = 0.0
                for max_calls, seconds in self._limits:
                    recent = [t for t in self._calls if now - t < seconds]
                    if len(recent) >= max_calls:
                        # The window frees up once the oldest of the last
                        # max_calls requests ages out.
                        wait = max(wait, recent[-max_calls] + seconds - now)
                if wait <= 0:
                    self._calls.append(now)
                    return
                self._sleep(wait)


rate_limiter = RateLimiter(DEV_KEY_RATE_LIMITS)


def _check_region(region: str) -> None:
    if region not in _ROUTING_REGIONS:
        raise RiotAPIError(500, "RIOT_REGION must be a valid Riot routing region.")


def _get_json(url: str, api_key: str, not_found: str):
    rate_limiter.acquire()
    request = Request(
        url,
        headers={"X-Riot-Token": api_key, "User-Agent": USER_AGENT},
    )
    try:
        with urlopen(request, timeout=10) as response:
            return json.loads(response.read())
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        error.close()
        if error.code == 404:
            raise RiotAPIError(404, not_found) from error
        if error.code == 401:
            raise RiotAPIError(
                502,
                "Riot API returned 401 Unauthorized; RIOT_API_KEY is invalid or "
                "expired (development keys expire every 24 hours).",
            ) from error
        if error.code == 403:
            raise RiotAPIError(
                502,
                "Riot API returned 403 Forbidden; the request was blocked or this "
                "key cannot access that endpoint.",
            ) from error
        if error.code == 429:
            wait = f" Try again in {retry_after} seconds." if retry_after else ""
            raise RiotAPIError(503, f"Riot API rate limit exceeded.{wait}") from error
        raise RiotAPIError(502, "Riot API returned an error.") from error
    except (TimeoutError, URLError) as error:
        raise RiotAPIError(502, "Could not connect to Riot API.") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RiotAPIError(502, "Riot API returned an invalid response.") from error


def get_account_by_riot_id(
    game_name: str,
    tag_line: str,
    api_key: str,
    region: str,
) -> Player:
    _check_region(region)
    url = (
        f"https://{region}.api.riotgames.com/riot/account/v1/accounts/"
        f"by-riot-id/{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
    )
    account = _get_json(url, api_key, "Riot account not found.")

    if not isinstance(account, dict) or not all(
        isinstance(account.get(field), str)
        for field in ("gameName", "tagLine", "puuid")
    ):
        raise RiotAPIError(502, "Riot API returned an invalid account.")

    return Player(
        game_name=account["gameName"],
        tag_line=account["tagLine"],
        puuid=account["puuid"],
        region=region,
    )


def get_match_ids(
    puuid: str,
    api_key: str,
    region: str,
    count: int = 20,
    start_time: int | None = None,
    queue: int | None = None,
) -> list[str]:
    """Match-V5: the player's most recent match IDs, newest first.

    start_time (epoch seconds) limits the list to games played after it, and
    queue (e.g. 420 for Ranked Solo/Duo) to games from that queue.
    """
    _check_region(region)
    if not PUUID_PATTERN.match(puuid):
        raise RiotAPIError(400, "Invalid PUUID.")
    params = {"start": 0, "count": count}
    if start_time is not None:
        params["startTime"] = start_time
    if queue is not None:
        params["queue"] = queue
    query = urlencode(params)
    url = (
        f"https://{region}.api.riotgames.com/lol/match/v5/matches/"
        f"by-puuid/{puuid}/ids?{query}"
    )
    match_ids = _get_json(url, api_key, "No match history found for that player.")
    if not isinstance(match_ids, list) or not all(
        isinstance(match_id, str) and MATCH_ID_PATTERN.match(match_id)
        for match_id in match_ids
    ):
        raise RiotAPIError(502, "Riot API returned an invalid match list.")
    return match_ids


def _get_match_resource(match_id: str, api_key: str, region: str, suffix: str):
    _check_region(region)
    if not MATCH_ID_PATTERN.match(match_id):
        raise RiotAPIError(400, "Invalid match ID.")
    url = f"https://{region}.api.riotgames.com/lol/match/v5/matches/{match_id}{suffix}"
    data = _get_json(url, api_key, "Riot match not found.")
    if not isinstance(data, dict) or not isinstance(data.get("info"), dict):
        raise RiotAPIError(502, "Riot API returned an invalid match.")
    return data


def get_match(match_id: str, api_key: str, region: str) -> dict:
    """Match-V5: full details for one match."""
    return _get_match_resource(match_id, api_key, region, "")


def get_match_timeline(match_id: str, api_key: str, region: str) -> dict:
    """Match-V5: minute-by-minute frames and events for one match."""
    return _get_match_resource(match_id, api_key, region, "/timeline")
