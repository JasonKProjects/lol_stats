import json
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


_TRACKED_ACCOUNTS_ERROR = (
    "TRACKED_ACCOUNTS must be a JSON array of objects with "
    "game_name and tag_line strings."
)


def _load_tracked_accounts():
    try:
        accounts = json.loads(os.getenv("TRACKED_ACCOUNTS", "[]"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{_TRACKED_ACCOUNTS_ERROR} Invalid JSON: {error}") from error
    if not isinstance(accounts, list) or any(
        not isinstance(account, dict)
        or not isinstance(account.get("game_name"), str)
        or not isinstance(account.get("tag_line"), str)
        for account in accounts
    ):
        raise ValueError(_TRACKED_ACCOUNTS_ERROR)
    return accounts


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "development-only-change-me")
    RIOT_API_KEY = os.getenv("RIOT_API_KEY", "")
    RIOT_REGION = os.getenv("RIOT_REGION", "americas")
    DEBUG = os.getenv("FLASK_DEBUG", "0").lower() in {"1", "true", "yes"}
    TRACKED_ACCOUNTS = _load_tracked_accounts()
    # True only while export_site.py renders the read-only Netlify snapshot.
    STATIC_SITE = False
    SNAPSHOT_TIME = None
