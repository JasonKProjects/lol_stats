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
| Lookups | `/lookups` | Gather PUUIDs for followed accounts, then run lookup requests. |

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
requirements.txt     Python dependencies
requirements-dev.txt Development dependencies, including Ruff
pyproject.toml       Ruff lint and format configuration
.env                 Local secrets and settings (not committed)
.env.example         Environment variable template
```
