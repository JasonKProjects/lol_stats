# League Stats

A fun personal project for Jason to experiment with random League of Legends stats using Riot's free-tier developer API. The app is built with Flask and organized in an MVC-style structure.

## Requirements

- Python 3.14
- pip

## Setup on Windows

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `SECRET_KEY` and `RIOT_API_KEY` in `.env`. Keep `.env` private; it is excluded from Git.
Set `RIOT_REGION` to the account's Riot routing region (`americas`, `europe`,
`asia`, or `sea`).

Tracked Riot IDs are stored in the local, Git-ignored `.env` file as a JSON array in `TRACKED_ACCOUNTS`. For example:

```dotenv
TRACKED_ACCOUNTS='[{"game_name":"PlayerName","tag_line":"NA1"}]'
```

Add one object per account. Riot IDs stay local and are not committed; `.env.example` contains an empty list as a template.

`TRACKED_ACCOUNTS` only seeds the list the first time the app runs. After that,
tracked accounts (including follow state and gathered PUUIDs) are saved in
`instance/tracked_accounts.json`, which is Git-ignored. Delete that file to
re-seed from `.env`.

## Pages

| Page | Path | What it does |
|---|---|---|
| Home | `/` | Welcome page. |
| About | `/about` | What the project does and how it works. |
| Tracked Accounts | `/tracked-accounts` | Add accounts by Riot ID name and tag, and follow or unfollow each one. |
| Lookups | `/lookups` | Tabs: **Gather PUUIDs** for followed accounts, **Match Sync Status** to sync games and see when each account last synced, and **Match History** with one sub-tab per player. The URL hash (`#puuids`, `#sync`, `#history`) opens a tab directly. |

Lookup request buttons belong in `#lookup-requests` in
`app/templates/lookups.html`. Give each one a `data-requires-puuids` attribute
and `app/static/js/app.js` keeps it disabled until every followed account has a
PUUID.

The pages use this JSON API:

| Method | Path | Body |
|---|---|---|
| `GET` | `/api/tracked-accounts` | |
| `POST` | `/api/tracked-accounts` | `{"riot_id": "name#tag"}` |
| `POST` | `/api/tracked-accounts/following` | `{"riot_id": "name#tag", "following": true}` |
| `POST` | `/api/tracked-accounts/puuids` | Fetches missing PUUIDs for followed accounts. |
| `GET` | `/api/matches/by-puuid/<puuid>` | Saved match history (no Riot calls). |
| `POST` | `/api/matches/by-puuid/<puuid>/sync` | Fetches games played since the last sync. |
| `GET` | `/api/matches/<match_id>` | Full Match-V5 match details. |
| `GET` | `/api/matches/<match_id>/timeline?puuid=<puuid>` | That player's gold, CS, level and XP per minute, each with its diff against the lane opponent (same role, other team), plus the opponent's champion; and `gold_graph`: both teams' gold per minute from the player's side, with the kills, epic monsters and buildings each team took. |

## Match history sync

**Sync matches** on the Lookups page asks Match-V5 for up to 20 Ranked
Solo/Duo games (queue 420) per followed account, starting after the newest game
already saved. Other queues, including Ranked Flex, are not fetched. The first
sync gets the 20 most recent games; later syncs only get new ones. If a
player has played more than 20 games since the last sync, the oldest of
those are skipped and the page says so.

Match-V5 has no batch call, so each new game costs one request. The client
paces requests to stay under the development key limits (20 per second,
100 per 2 minutes), so a first sync of several accounts takes a couple of
minutes. Finished matches never change, so each match is fetched once and
saved in the Git-ignored `instance/` folder:

```text
instance/match_history.json   per-player summaries and last sync time
instance/matches/<id>.json    full match details
instance/timelines/<id>.json  raw timelines, kept only from before lane_timelines existed
instance/lane_timelines/<id>.json  per-game timeline tables (about 10 KB each)
instance/stats_at_15.json     15-minute and team stats per followed account
```

### 15-minute lane stats

Each sync also reads the timeline of every one of a player's newest 20 games
that doesn't have stats yet (one extra request per game, done once) and saves
its stats at 15 minutes:

- **Gold diff:** the player's total gold minus their lane opponent's (the
  enemy with the same role). Empty if no opponent was found.
- **Damage dealt:** total damage to champions.
- **Damage taken:** total damage taken from every source.

### Team totals

Each game also gets end-of-game totals for the player's team and the enemy
team, added up from the saved match details (no extra requests):

- **CS:** lane minions plus jungle monsters.
- **Gold:** total gold earned.
- **Damage to champions** by type: physical, magic and true.
- **Healing and shielding:** total healing (including self-healing) plus
  shields on teammates. Riot doesn't report shields a player puts on
  themselves.

A `diff` for each of these is the player's team minus the enemy team, so a
positive number means the player's team had more.

### MVP, hard carry and leppy tags

Each game of 15 minutes or more gets tags, worked out from the saved match
details (no extra requests). Every player gets two scores:

- **Impact:** their share of the team's kill participation, damage to
  champions, gold, damage soaked (taken plus mitigated), damage to objectives,
  vision and deaths (fewer is better), compared with what's typical for their
  role. 1.0 is typical. Kill participation counts most for junglers and
  supports, then mid, then bot, and least for top. Junglers need less damage
  in short games.
- **Lane score:** their edge over the enemy in the same role, from -10 to +10.

Tags only go to the winning team:

- **MVP:** the highest impact on the winning team.
- **Hard carry:** the MVP, with impact of 1.30 or more while the other four
  average 0.92 or less.
- **Leppy:** either of these, on a win (never for the MVP):
  - **Whole game:** far below what's normal for their role on a win (1.75
    standard deviations below on impact and 1.25 below on lane score): the
    team won without them.
  - **Early game:** lost their lane badly by 15 minutes, even if they caught
    up later. They must be behind in both gold and XP, and score 2.25 or more:
    - gold behind divided by a role's bad-lane size, plus XP behind divided
      by the same (top 2,000 / 2,000, jungle 1,100 / 1,000, mid 1,300 /
      1,250);
    - plus 0.4 for each death before 15 minutes beyond the usual two.
    - Bot and support are measured as a duo against the enemy duo (2,600 gold
      / 1,250 XP), since kills in that lane can land on either player: an
      enemy mage support can out-gold a support whose duo still won the lane.
      Their score is then scaled by their share of the duo's deaths (half is
      1x, from 0.5x up to 1.5x).

    About 1 in 8 non-MVP winners qualify. This uses the timeline, so it is
    only checked for tracked accounts. Hover the Leppy badge to see the
    numbers.

The thresholds and role averages are in `app/models/game_tags.py`. Changing
them and bumping `TAGS_VERSION` retags saved games on the next sync.

### Stats file

Games that ended before 15 minutes have no stats. After each sync,
`instance/stats_at_15.json` is rewritten with every followed account's newest
20 games that have stats, ready to average.

Each timeline read from Riot also leaves a small per-game table in
`instance/lane_timelines/`, which the Details view and the Netlify snapshot
use instead of the 1.4 MB raw timeline.

### Team comps

A game's **Details** button opens both teams' champions by role, top to
support, with each player's name (hover for the full Riot ID) and your own
pick highlighted. Comps come from the saved match details, so every sync fills
them in without extra requests.

### Gold graph

Under the team comps, Details shows a graph of the team gold difference, your team
minus the enemy, with a point every minute (Riot's timeline resolution) and
one at the end of the game. Above the line is blue (your team ahead), below it
red. Under the graph, one row per team marks each kill and each dragon, Baron,
Rift Herald, Voidgrub, Atakhan, tower and inhibitor at the second it happened.
Hovering (or focusing the graph and using the arrow keys) shows that minute's
gold for both teams and what happened in it. The table under the graph has a
Team gold diff column with the same numbers.

Tables saved before the graph existed are rebuilt from Riot the first time
they're needed, one timeline request per game.

## Riot account lookup

The account lookup endpoint uses Account-V1 to resolve a Riot ID to its PUUID:

```text
GET /api/accounts/<game_name>/<tag_line>
```

For example, with the development server running, visit
`http://127.0.0.1:5000/api/accounts/PlayerName/NA1`. The JSON response includes
the Riot ID, PUUID, and configured routing region. A missing API key, unknown
account, invalid region, or Riot API error is returned as a JSON error response.

For development tools, install Ruff:

```powershell
python -m pip install -r requirements-dev.txt
```

## Run

```powershell
python run.py
```

Open the local URL printed by Flask. Debug mode is enabled by the local `.env` setting and should be disabled outside development.

## Publish a snapshot on Netlify

Netlify can't run this Flask app, but it can host a read-only copy: the home,
About and Lookups pages with each followed player's newest 20 games, tags and
timelines. There is no syncing or account editing on the hosted copy, and no
Riot key or PUUID goes into it (players show up as `player-1`, `player-2`, ...).

1. Renew the Riot development key in `.env` if it has expired (they last 24
   hours).
2. Double-click `update_site.bat`, or run:

   ```powershell
   .venv\Scripts\python.exe export_site.py --sync
   ```

   This syncs every followed account, then rebuilds the `netlify_site` folder.
   Leave out `--sync` to export what is already saved. A game's timeline is
   included when it has been read from Riot once; with an expired key the
   export still works and the rest say "Timeline not included".
3. Upload the folder:
   - First time: open <https://app.netlify.com/drop> and drag `netlify_site`
     onto the page. Netlify gives the site an address, which you can rename
     under Site configuration.
   - Updates: open the site in Netlify, go to Deploys, and drag `netlify_site`
     onto the drop area there. The address stays the same.

`netlify_site` holds your friends' game data, so it is git-ignored. Each export
replaces the whole folder; the export refuses to clear a folder it didn't make.
To look at it before uploading:

```powershell
.venv\Scripts\python.exe -m http.server 5050 --directory netlify_site
```

## Code quality

Ruff settings are in `pyproject.toml`. Run linting and formatting checks with:

```powershell
python -m ruff check .
python -m ruff format --check .
```

To apply automatic formatting, run `python -m ruff format .`.

## Structure

```text
app/
  config.py
  controllers/       Flask routes: pages and JSON APIs
  models/            Application data models
  services/          Riot API client and tracked-account store
  static/            CSS, JavaScript, and images
  templates/         Jinja HTML views
run.py               Application entry point
export_site.py       Builds the read-only Netlify snapshot (netlify_site/)
update_site.bat      Double-click: sync, then export_site.py
requirements.txt     Python dependencies
requirements-dev.txt Development dependencies, including Ruff
pyproject.toml       Ruff lint and format configuration
.env                 Local secrets and settings (not committed)
.env.example         Environment variable template
```
