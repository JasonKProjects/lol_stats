import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.models import Player
from app.services.riot_api import RiotAPIError

LOOKUP = "app.controllers.accounts_controller.get_account_by_riot_id"


def make_config(accounts_file: Path, api_key: str = "test-api-key"):
    class TestConfig:
        TESTING = True
        SECRET_KEY = "test-secret"
        RIOT_API_KEY = api_key
        RIOT_REGION = "americas"
        TRACKED_ACCOUNTS = [
            {"game_name": "TestOne", "tag_line": "NA1"},
            {"game_name": "Test Two", "tag_line": "EUW"},
        ]
        ACCOUNTS_FILE = accounts_file

    return TestConfig


def fake_lookup(game_name, tag_line, _api_key, region):
    return Player(game_name, tag_line, f"puuid-{game_name}", region)


class TrackedAccountsApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.app = create_app(make_config(Path(self._tmp.name) / "accounts.json"))
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def test_lists_seeded_accounts_not_ready_without_puuids(self):
        response = self.client.get("/api/tracked-accounts")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [a["riot_id"] for a in response.json["accounts"]],
            ["TestOne#NA1", "Test Two#EUW"],
        )
        self.assertFalse(response.json["puuids_ready"])

    def test_adds_account_from_combined_riot_id(self):
        response = self.client.post(
            "/api/tracked-accounts", json={"riot_id": "Some Spaced Name#TAG1"}
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["added"]["game_name"], "Some Spaced Name")
        self.assertEqual(response.json["added"]["tag_line"], "TAG1")
        self.assertTrue(response.json["added"]["following"])

    def test_add_rejects_bad_input(self):
        for body in [{"riot_id": "missing-tag"}, {"riot_id": "TestOne#NA1"}, ["nope"]]:
            with self.subTest(body=body):
                response = self.client.post("/api/tracked-accounts", json=body)
                self.assertIn(response.status_code, {400, 409})
                self.assertIn("error", response.json)

    def test_toggle_following_requires_boolean(self):
        response = self.client.post(
            "/api/tracked-accounts/following",
            json={"riot_id": "TestOne#NA1", "following": "no"},
        )

        self.assertEqual(response.status_code, 400)

    @patch(LOOKUP, side_effect=fake_lookup)
    def test_gathers_puuids_for_followed_accounts_only(self, mock_lookup):
        self.client.post(
            "/api/tracked-accounts/following",
            json={"riot_id": "Test Two#EUW", "following": False},
        )

        response = self.client.post("/api/tracked-accounts/puuids")

        self.assertEqual(response.status_code, 200)
        mock_lookup.assert_called_once()
        self.assertEqual(mock_lookup.call_args.args[:2], ("TestOne", "NA1"))
        self.assertTrue(response.json["puuids_ready"])
        accounts = {a["riot_id"]: a for a in response.json["accounts"]}
        self.assertEqual(accounts["TestOne#NA1"]["puuid"], "puuid-TestOne")
        self.assertIsNone(accounts["Test Two#EUW"]["puuid"])

    @patch(LOOKUP, side_effect=fake_lookup)
    def test_following_an_account_without_puuid_locks_requests_again(self, _lookup):
        self.client.post("/api/tracked-accounts/puuids")
        self.assertTrue(self.client.get("/api/tracked-accounts").json["puuids_ready"])

        self.client.post("/api/tracked-accounts", json={"riot_id": "New Player#NEW"})

        self.assertFalse(self.client.get("/api/tracked-accounts").json["puuids_ready"])

    @patch(LOOKUP, side_effect=fake_lookup)
    def test_does_not_refetch_existing_puuids(self, mock_lookup):
        self.client.post("/api/tracked-accounts/puuids")
        mock_lookup.reset_mock()

        response = self.client.post("/api/tracked-accounts/puuids")

        mock_lookup.assert_not_called()
        self.assertEqual(response.json["results"], [])

    @patch(LOOKUP)
    def test_not_found_account_is_reported_and_others_continue(self, mock_lookup):
        mock_lookup.side_effect = [
            RiotAPIError(404, "Riot account not found."),
            Player("Test Two", "EUW", "puuid-2", "americas"),
        ]

        response = self.client.post("/api/tracked-accounts/puuids")

        self.assertEqual(
            response.json["results"],
            [
                {"riot_id": "TestOne#NA1", "error": "Riot account not found."},
                {"riot_id": "Test Two#EUW"},
            ],
        )
        self.assertFalse(response.json["puuids_ready"])

    @patch(LOOKUP, side_effect=RiotAPIError(502, "Riot API returned 401 Unauthorized"))
    def test_key_error_stops_after_first_account(self, mock_lookup):
        response = self.client.post("/api/tracked-accounts/puuids")

        mock_lookup.assert_called_once()
        self.assertEqual(response.json["results"][1]["error"], "Skipped.")

    def test_gather_without_api_key(self):
        app = create_app(make_config(Path(self._tmp.name) / "other.json", api_key=""))

        response = app.test_client().post("/api/tracked-accounts/puuids")

        self.assertEqual(response.status_code, 503)


class PageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app = create_app(make_config(Path(self._tmp.name) / "accounts.json"))
        self.client = app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def test_pages_render_with_nav_and_active_link(self):
        pages = {
            "/": "Home",
            "/about": "About",
            "/tracked-accounts": "Tracked Accounts",
            "/lookups": "Lookups",
        }
        for path, label in pages.items():
            with self.subTest(path=path):
                response = self.client.get(path)
                html = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn("Leppy&#39;s LoL Lookups", html)
                for other in pages.values():
                    self.assertIn(f">{other}</a>", html)
                self.assertIn(f'aria-current="page">{label}</a>', html)

    def test_lookups_has_three_tabs_with_panels(self):
        html = self.client.get("/lookups").get_data(as_text=True)

        for hash_name, label in (
            ("puuids", "Gather PUUIDs"),
            ("sync", "Match Sync Status"),
            ("history", "Match History"),
        ):
            with self.subTest(tab=label):
                self.assertIn(f'aria-controls="panel-{hash_name}"', html)
                self.assertIn(f'data-hash="{hash_name}">{label}</button>', html)
                self.assertIn(f'id="panel-{hash_name}"', html)

    def test_home_credits_author(self):
        html = self.client.get("/").get_data(as_text=True)

        self.assertIn("Authored by Jason", html)
