from dataclasses import asdict

from flask import Blueprint, current_app, jsonify, render_template

from app.services.match_store import SYNC_COUNT
from app.services.riot_api import RiotAPIError, get_account_by_riot_id

main = Blueprint("main", __name__)

SITE_NAME = "Leppy's LoL Lookups"
AUTHOR = "Jason"


@main.app_context_processor
def site_details():
    return {
        "site_name": SITE_NAME,
        "author": AUTHOR,
        # Read-only snapshot for Netlify: no server, so no syncing or editing.
        "static_site": current_app.config.get("STATIC_SITE", False),
        "snapshot_time": current_app.config.get("SNAPSHOT_TIME"),
    }


@main.get("/")
def index():
    return render_template("index.html", active_page="home")


@main.get("/about")
def about():
    return render_template("about.html", active_page="about")


@main.get("/tracked-accounts")
def tracked_accounts():
    return render_template("tracked_accounts.html", active_page="tracked")


@main.get("/lookups")
def lookups():
    return render_template("lookups.html", active_page="lookups", sync_count=SYNC_COUNT)


@main.get("/api/accounts/<string:game_name>/<string:tag_line>")
def account_by_riot_id(game_name: str, tag_line: str):
    api_key = current_app.config["RIOT_API_KEY"]
    if not api_key:
        return jsonify(error="RIOT_API_KEY is not configured."), 503

    try:
        account = get_account_by_riot_id(
            game_name,
            tag_line,
            api_key,
            current_app.config["RIOT_REGION"],
        )
    except RiotAPIError as error:
        return jsonify(error=str(error)), error.status_code

    return jsonify(asdict(account))
