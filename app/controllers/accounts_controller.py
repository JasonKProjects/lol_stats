"""JSON API behind the Tracked Accounts and Lookups pages."""

from flask import Blueprint, current_app, jsonify, request

from app.models import TrackedAccount
from app.services.account_store import AccountStore, AccountStoreError
from app.services.riot_api import RiotAPIError, get_account_by_riot_id

accounts_api = Blueprint("accounts_api", __name__, url_prefix="/api/tracked-accounts")


def _store() -> AccountStore:
    return current_app.extensions["account_store"]


def _serialize(account: TrackedAccount) -> dict:
    return {
        "riot_id": account.riot_id,
        "game_name": account.game_name,
        "tag_line": account.tag_line,
        "following": account.following,
        "puuid": account.puuid,
    }


def _puuids_ready(accounts: list[TrackedAccount]) -> bool:
    """True when at least one account is followed and every followed one has a PUUID."""
    followed = [account for account in accounts if account.following]
    return bool(followed) and all(account.puuid for account in followed)


def _state(**extra) -> dict:
    accounts = _store().list()
    return {
        "accounts": [_serialize(account) for account in accounts],
        "puuids_ready": _puuids_ready(accounts),
        **extra,
    }


def _json_body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise AccountStoreError(400, "Request body must be a JSON object.")
    return body


@accounts_api.errorhandler(AccountStoreError)
def _store_error(error: AccountStoreError):
    return jsonify(error=str(error)), error.status_code


@accounts_api.get("")
def list_accounts():
    return jsonify(_state())


@accounts_api.post("")
def add_account():
    account = _store().add(_json_body().get("riot_id", ""))
    return jsonify(_state(added=_serialize(account))), 201


@accounts_api.post("/following")
def set_following():
    body = _json_body()
    following = body.get("following")
    if not isinstance(following, bool):
        raise AccountStoreError(400, "following must be true or false.")
    _store().set_following(body.get("riot_id", ""), following)
    return jsonify(_state())


@accounts_api.post("/puuids")
def gather_puuids():
    """Fetch PUUIDs for followed accounts that don't have one yet."""
    api_key = current_app.config["RIOT_API_KEY"]
    if not api_key:
        raise AccountStoreError(503, "RIOT_API_KEY is not configured.")

    store = _store()
    pending = [
        account for account in store.list() if account.following and not account.puuid
    ]
    results = []
    for index, account in enumerate(pending):
        try:
            player = get_account_by_riot_id(
                account.game_name,
                account.tag_line,
                api_key,
                current_app.config["RIOT_REGION"],
            )
        except RiotAPIError as error:
            results.append({"riot_id": account.riot_id, "error": str(error)})
            if error.status_code != 404:
                # Key, rate-limit and network errors will hit every account;
                # stop instead of repeating the same failing call.
                results.extend(
                    {"riot_id": skipped.riot_id, "error": "Skipped."}
                    for skipped in pending[index + 1 :]
                )
                break
            continue
        store.record_puuid(account.key, player.game_name, player.tag_line, player.puuid)
        results.append({"riot_id": f"{player.game_name}#{player.tag_line}"})

    return jsonify(_state(results=results))
