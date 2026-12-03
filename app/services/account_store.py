"""Tracked accounts, persisted to a local JSON file.

The file lives in Flask's instance folder (Git-ignored). On first use it is
seeded from TRACKED_ACCOUNTS in .env; after that the file is the source of
truth, so accounts added or unfollowed in the UI survive restarts.
"""

import json
import os
import threading
from dataclasses import asdict
from pathlib import Path

from app.models import TrackedAccount, riot_id_key

GAME_NAME_LENGTH = (3, 16)
TAG_LINE_LENGTH = (3, 5)


class AccountStoreError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def parse_riot_id(riot_id: str) -> tuple[str, str]:
    """Split "name#tag" into its parts. The name may contain spaces."""
    game_name, separator, tag_line = (riot_id or "").strip().rpartition("#")
    game_name = " ".join(game_name.split())
    tag_line = tag_line.strip()
    if not separator or not game_name or not tag_line:
        raise AccountStoreError(400, "Enter a Riot ID as name#tag.")
    if not GAME_NAME_LENGTH[0] <= len(game_name) <= GAME_NAME_LENGTH[1]:
        raise AccountStoreError(
            400,
            f"Riot ID name must be {GAME_NAME_LENGTH[0]}-{GAME_NAME_LENGTH[1]} "
            "characters.",
        )
    if not (
        TAG_LINE_LENGTH[0] <= len(tag_line) <= TAG_LINE_LENGTH[1] and tag_line.isalnum()
    ):
        raise AccountStoreError(
            400,
            f"Riot tag must be {TAG_LINE_LENGTH[0]}-{TAG_LINE_LENGTH[1]} letters "
            "or numbers.",
        )
    return game_name, tag_line


class AccountStore:
    def __init__(self, path: Path | str, seed_accounts: list[dict]):
        self.path = Path(path)
        self._seed_accounts = seed_accounts
        self._lock = threading.Lock()

    def list(self) -> list[TrackedAccount]:
        with self._lock:
            return self._read()

    def add(self, riot_id: str) -> TrackedAccount:
        game_name, tag_line = parse_riot_id(riot_id)
        account = TrackedAccount(game_name=game_name, tag_line=tag_line)
        with self._lock:
            accounts = self._read()
            if any(existing.key == account.key for existing in accounts):
                raise AccountStoreError(409, f"{account.riot_id} is already tracked.")
            accounts.append(account)
            self._write(accounts)
        return account

    def set_following(self, riot_id: str, following: bool) -> TrackedAccount:
        key = riot_id_key(*parse_riot_id(riot_id))
        with self._lock:
            accounts = self._read()
            account = self._find(accounts, key)
            account.following = following
            self._write(accounts)
        return account

    def record_puuid(
        self, key: str, game_name: str, tag_line: str, puuid: str
    ) -> TrackedAccount:
        """Save a PUUID, adopting Riot's official spelling of the Riot ID."""
        with self._lock:
            accounts = self._read()
            account = self._find(accounts, key)
            account.game_name = game_name
            account.tag_line = tag_line
            account.puuid = puuid
            self._write(accounts)
        return account

    @staticmethod
    def _find(accounts: list[TrackedAccount], key: str) -> TrackedAccount:
        for account in accounts:
            if account.key == key:
                return account
        raise AccountStoreError(404, "That account is not tracked.")

    def _read(self) -> list[TrackedAccount]:
        if not self.path.exists():
            accounts = self._from_seed()
            self._write(accounts)
            return accounts
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return [
                TrackedAccount(
                    game_name=item["game_name"],
                    tag_line=item["tag_line"],
                    following=bool(item.get("following", True)),
                    puuid=item.get("puuid"),
                )
                for item in raw
            ]
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise AccountStoreError(
                500, f"Could not read tracked accounts from {self.path.name}."
            ) from error

    def _from_seed(self) -> list[TrackedAccount]:
        accounts: list[TrackedAccount] = []
        for item in self._seed_accounts:
            account = TrackedAccount(item["game_name"], item["tag_line"])
            if all(existing.key != account.key for existing in accounts):
                accounts.append(account)
        return accounts

    def _write(self, accounts: list[TrackedAccount]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps([asdict(account) for account in accounts], indent=2),
            encoding="utf-8",
        )
        os.replace(temp_path, self.path)
