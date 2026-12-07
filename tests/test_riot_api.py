import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from app.services.riot_api import (
    RateLimiter,
    RiotAPIError,
    get_account_by_riot_id,
    get_match,
    get_match_ids,
    get_match_timeline,
)


class RiotAccountServiceTests(unittest.TestCase):
    @patch("app.services.riot_api.urlopen")
    def test_fetches_account_and_returns_player(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = (
            b'{"gameName":"Player Name","tagLine":"NA1","puuid":"puuid-value"}'
        )

        player = get_account_by_riot_id(
            "Player Name",
            "NA1",
            "test-api-key",
            "americas",
        )

        request = mock_urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://americas.api.riotgames.com/riot/account/v1/accounts/"
            "by-riot-id/Player%20Name/NA1",
        )
        self.assertEqual(request.get_header("X-riot-token"), "test-api-key")
        # Riot's edge blocks urllib's default agent (403, error code 1010).
        user_agent = request.get_header("User-agent")
        self.assertIsNotNone(user_agent)
        self.assertNotIn("Python-urllib", user_agent)
        self.assertEqual(player.game_name, "Player Name")
        self.assertEqual(player.tag_line, "NA1")
        self.assertEqual(player.puuid, "puuid-value")
        self.assertEqual(player.region, "americas")

    def test_rejects_invalid_routing_region(self):
        with self.assertRaisesRegex(RiotAPIError, "RIOT_REGION"):
            get_account_by_riot_id("Player", "NA1", "test-api-key", "na")

    @patch(
        "app.services.riot_api.urlopen",
        side_effect=HTTPError(
            "https://americas.api.riotgames.com",
            404,
            "Not Found",
            {},
            None,
        ),
    )
    def test_reports_account_not_found(self, _mock_urlopen):
        with self.assertRaises(RiotAPIError) as context:
            get_account_by_riot_id("Missing", "NA1", "test-api-key", "americas")

        self.assertEqual(context.exception.status_code, 404)
        self.assertEqual(str(context.exception), "Riot account not found.")

    @patch("app.services.riot_api.urlopen")
    def test_distinguishes_unauthorized_api_key(self, mock_urlopen):
        mock_urlopen.side_effect = HTTPError(
            "https://americas.api.riotgames.com",
            401,
            "Unauthorized",
            {},
            None,
        )

        with self.assertRaises(RiotAPIError) as context:
            get_account_by_riot_id("Player", "NA1", "test-api-key", "americas")

        self.assertEqual(context.exception.status_code, 502)
        self.assertIn("401 Unauthorized", str(context.exception))
        self.assertIn("expired", str(context.exception))

    @patch("app.services.riot_api.urlopen")
    def test_distinguishes_forbidden_request(self, mock_urlopen):
        mock_urlopen.side_effect = HTTPError(
            "https://americas.api.riotgames.com",
            403,
            "Forbidden",
            {},
            None,
        )

        with self.assertRaises(RiotAPIError) as context:
            get_account_by_riot_id("Player", "NA1", "test-api-key", "americas")

        self.assertEqual(context.exception.status_code, 502)
        self.assertIn("403 Forbidden", str(context.exception))
        self.assertIn("blocked", str(context.exception))

    @patch("app.services.riot_api.urlopen")
    def test_rejects_invalid_riot_response(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(
            {"gameName": "Player"}
        ).encode()

        with self.assertRaisesRegex(RiotAPIError, "invalid account"):
            get_account_by_riot_id("Player", "NA1", "test-api-key", "americas")

    @patch("app.services.riot_api.urlopen")
    def test_rate_limit_message_includes_retry_after(self, mock_urlopen):
        mock_urlopen.side_effect = HTTPError(
            "https://americas.api.riotgames.com",
            429,
            "Too Many Requests",
            {"Retry-After": "7"},
            None,
        )

        with self.assertRaises(RiotAPIError) as context:
            get_account_by_riot_id("Player", "NA1", "test-api-key", "americas")

        self.assertEqual(context.exception.status_code, 503)
        self.assertIn("7 seconds", str(context.exception))


class MatchV5Tests(unittest.TestCase):
    @patch("app.services.riot_api.urlopen")
    def test_match_ids_url_with_start_time(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = (
            b'["NA1_2", "NA1_1"]'
        )

        match_ids = get_match_ids(
            "puuid-1",
            "test-api-key",
            "americas",
            count=20,
            start_time=1700000000,
            queue=420,
        )

        self.assertEqual(match_ids, ["NA1_2", "NA1_1"])
        self.assertEqual(
            mock_urlopen.call_args.args[0].full_url,
            "https://americas.api.riotgames.com/lol/match/v5/matches/by-puuid/"
            "puuid-1/ids?start=0&count=20&startTime=1700000000&queue=420",
        )

    @patch("app.services.riot_api.urlopen")
    def test_match_ids_without_start_time(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = b"[]"

        get_match_ids("puuid-1", "test-api-key", "americas")

        url = mock_urlopen.call_args.args[0].full_url
        self.assertNotIn("startTime", url)
        self.assertNotIn("queue", url)

    @patch("app.services.riot_api.urlopen")
    def test_rejects_unsafe_ids_before_calling_riot(self, mock_urlopen):
        with self.assertRaises(RiotAPIError):
            get_match_ids("../secret", "test-api-key", "americas")
        with self.assertRaises(RiotAPIError):
            get_match("../../etc", "test-api-key", "americas")

        mock_urlopen.assert_not_called()

    @patch("app.services.riot_api.urlopen")
    def test_timeline_url(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = (
            b'{"info": {"frames": []}}'
        )

        get_match_timeline("NA1_123", "test-api-key", "americas")

        self.assertEqual(
            mock_urlopen.call_args.args[0].full_url,
            "https://americas.api.riotgames.com/lol/match/v5/matches/NA1_123/timeline",
        )


class RateLimiterTests(unittest.TestCase):
    def test_waits_for_the_window_to_free_up(self):
        now = [0.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        limiter = RateLimiter(((2, 1.0), (3, 10.0)), clock=lambda: now[0], sleep=sleep)

        limiter.acquire()  # t=0
        limiter.acquire()  # t=0
        limiter.acquire()  # 2 per second: waits until t=1
        self.assertEqual(sleeps, [1.0])
        limiter.acquire()  # 3 per 10 seconds: waits until t=10
        self.assertEqual(now[0], 10.0)
