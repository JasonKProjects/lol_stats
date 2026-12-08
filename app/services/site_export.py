"""Build the read-only Netlify snapshot: one folder of plain files.

Pages are rendered by the Flask app itself (with STATIC_SITE on, which hides
syncing and editing); the JSON the Lookups page would normally get from the
API is written beside them under data/. Players get opaque ids (player-1,
player-2, ...) so no PUUID leaves this computer, and the finished folder is
checked for the Riot key and PUUIDs before it is kept.
"""

import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from flask import Flask

from app.services.match_store import (
    SYNC_COUNT,
    player_timeline,
    sync_matches,
    write_stats_file,
)
from app.services.riot_api import RiotAPIError

MARKER = ".lol-stats-export"
PAGES = {
    "/": "index.html",
    "/about": "about/index.html",
    "/lookups": "lookups/index.html",
}


class ExportError(Exception):
    pass


@dataclass
class ExportReport:
    out_dir: Path
    players: int = 0
    games: int = 0
    timelines: int = 0
    missing_timelines: int = 0
    notes: list[str] = field(default_factory=list)


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")


def _prepare(out_dir: Path) -> None:
    """Empty out_dir, but only if it is missing, empty or a previous export."""
    if out_dir.exists():
        if not out_dir.is_dir():
            raise ExportError(f"{out_dir} is a file, not a folder.")
        if any(out_dir.iterdir()) and not (out_dir / MARKER).exists():
            raise ExportError(
                f"{out_dir} has other files in it. Pick an empty or new folder."
            )
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    (out_dir / MARKER).write_text(
        "Made by export_site.py. Safe to delete; the next export replaces it.\n",
        encoding="utf-8",
    )


def _followed(app: Flask):
    accounts = app.extensions["account_store"].list()
    return [account for account in accounts if account.following and account.puuid]


def sync_all(app: Flask, report: ExportReport) -> None:
    """Sync every followed account, then rewrite the stats file."""
    api_key, region = app.config["RIOT_API_KEY"], app.config["RIOT_REGION"]
    if not api_key:
        report.notes.append("No RIOT_API_KEY in .env, so the sync was skipped.")
        return
    store = app.extensions["match_store"]
    followed = _followed(app)
    for account in followed:
        try:
            result = sync_matches(store, account.puuid, api_key, region)
        except RiotAPIError as error:
            # Failing before any game downloads means an expired key or no
            # connection, which would fail every account the same way.
            report.notes.append(f"Sync skipped: {error}")
            break
        if result["error"]:
            report.notes.append(
                f"Sync stopped early for {account.riot_id}: {result['error']}"
            )
    write_stats_file(store, [(a.riot_id, a.puuid) for a in followed])


def _check_output(out_dir: Path, secrets: list[str]) -> None:
    """Refuse to keep a folder that contains the Riot key or a PUUID."""
    secrets = [secret for secret in secrets if secret]
    for path in out_dir.rglob("*"):
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", errors="ignore")
        if "RGAPI-" in text or any(secret in text for secret in secrets):
            raise ExportError(
                f"{path.relative_to(out_dir)} contains the Riot key or a PUUID."
            )


def export_site(
    app: Flask, out_dir: Path | str, fetch_timelines: bool = True
) -> ExportReport:
    """Write the snapshot to out_dir and return what went into it."""
    out_dir = Path(out_dir).resolve()
    report = ExportReport(out_dir)
    app.config["STATIC_SITE"] = True
    app.config["SNAPSHOT_TIME"] = datetime.now().strftime("%b %d, %Y at %I:%M %p")
    _prepare(out_dir)

    try:
        _export(app, out_dir, report, fetch_timelines)
        followed = _followed(app)
        _check_output(
            out_dir,
            [app.config["RIOT_API_KEY"]] + [account.puuid for account in followed],
        )
    except Exception:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return report


def _export(
    app: Flask, out_dir: Path, report: ExportReport, fetch_timelines: bool
) -> None:
    client = app.test_client()
    for url, filename in PAGES.items():
        response = client.get(url)
        if response.status_code != 200:
            raise ExportError(f"{url} returned {response.status_code}.")
        target = out_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.data)

    shutil.copytree(
        Path(app.static_folder),
        out_dir / "static",
        ignore=shutil.ignore_patterns(".*"),
    )

    store = app.extensions["match_store"]
    api_key, region = app.config["RIOT_API_KEY"], app.config["RIOT_REGION"]
    fetch = fetch_timelines and bool(api_key)
    accounts = []
    for index, account in enumerate(_followed(app), start=1):
        player_id = f"player-{index}"
        accounts.append(
            {
                "game_name": account.game_name,
                "tag_line": account.tag_line,
                "riot_id": account.riot_id,
                "following": True,
                "puuid": player_id,
            }
        )
        response = client.get(f"/api/matches/by-puuid/{account.puuid}")
        if response.status_code != 200:
            raise ExportError(f"Could not read saved games for {account.riot_id}.")
        history = response.get_json()
        history["puuid"] = player_id
        _write(out_dir / "data" / "matches" / f"{player_id}.json", history)
        report.games += len(history["matches"])

        for match in history["matches"][:SYNC_COUNT]:
            match_id = match["match_id"]
            try:
                tables = store.lane_timelines(match_id, api_key, region, fetch=fetch)
            except RiotAPIError as error:
                # Usually an expired key: stop asking Riot, keep exporting.
                if fetch:
                    report.notes.append(f"Stopped fetching timelines: {error}")
                fetch = False
                tables = None
            entry = player_timeline(tables, account.puuid)
            if entry is None:
                report.missing_timelines += 1
                continue
            _write(
                out_dir / "data" / "timelines" / f"{match_id}_{player_id}.json",
                {"match_id": match_id, **entry},
            )
            report.timelines += 1

    _write(out_dir / "data" / "accounts.json", accounts)
    report.players = len(accounts)
