import json
import tempfile
import unittest
from pathlib import Path

from app.services.account_store import AccountStore, AccountStoreError, parse_riot_id


class ParseRiotIdTests(unittest.TestCase):
    def test_splits_name_and_tag(self):
        self.assertEqual(parse_riot_id("Player#NA1"), ("Player", "NA1"))

    def test_keeps_spaces_in_name_and_collapses_extra_whitespace(self):
        self.assertEqual(
            parse_riot_id("  Some  Spaced  Name # TAG1 "), ("Some Spaced Name", "TAG1")
        )

    def test_uses_last_hash_as_separator(self):
        self.assertEqual(parse_riot_id("We#ird#TAG"), ("We#ird", "TAG"))

    def test_rejects_invalid_ids(self):
        for riot_id in [
            "",
            "NoTag",
            "#NA1",
            "Player#",
            "ab#NA1",
            "Player#N",
            "Player#NA!1",
        ]:
            with self.subTest(riot_id=riot_id), self.assertRaises(AccountStoreError):
                parse_riot_id(riot_id)


class AccountStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "data" / "tracked_accounts.json"
        self.seed = [
            {"game_name": "TestOne", "tag_line": "NA1"},
            {"game_name": "Test Two", "tag_line": "EUW"},
        ]
        self.store = AccountStore(self.path, self.seed)

    def tearDown(self):
        self._tmp.cleanup()

    def test_seeds_from_env_on_first_use_and_persists(self):
        accounts = self.store.list()

        self.assertEqual([a.riot_id for a in accounts], ["TestOne#NA1", "Test Two#EUW"])
        self.assertTrue(all(a.following and a.puuid is None for a in accounts))
        self.assertTrue(self.path.exists())

    def test_file_wins_over_seed_after_first_run(self):
        self.store.add("Added#ADD")
        reopened = AccountStore(self.path, [{"game_name": "Other", "tag_line": "X1Y"}])

        self.assertEqual(
            [a.riot_id for a in reopened.list()],
            ["TestOne#NA1", "Test Two#EUW", "Added#ADD"],
        )

    def test_add_rejects_duplicates_ignoring_case_and_spaces(self):
        with self.assertRaises(AccountStoreError) as context:
            self.store.add("testtwo#euw")

        self.assertEqual(context.exception.status_code, 409)

    def test_set_following_persists(self):
        self.store.set_following("Test Two#EUW", False)

        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual([item["following"] for item in saved], [True, False])

    def test_set_following_unknown_account(self):
        with self.assertRaises(AccountStoreError) as context:
            self.store.set_following("Nobody#NA1", True)

        self.assertEqual(context.exception.status_code, 404)

    def test_record_puuid_adopts_official_spelling(self):
        account = self.store.list()[0]

        self.store.record_puuid(account.key, "Test One", "NA1", "puuid-1")

        saved = self.store.list()[0]
        self.assertEqual(saved.riot_id, "Test One#NA1")
        self.assertEqual(saved.puuid, "puuid-1")

    def test_corrupt_file_reports_clear_error(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")

        with self.assertRaises(AccountStoreError) as context:
            self.store.list()

        self.assertEqual(context.exception.status_code, 500)
