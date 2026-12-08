"""Build the read-only site snapshot for Netlify.

    .venv\\Scripts\\python.exe export_site.py           # export saved data
    .venv\\Scripts\\python.exe export_site.py --sync    # sync from Riot first

Then drag the netlify_site folder onto Netlify (see README).
"""

import argparse
import sys

from app import create_app
from app.services.site_export import ExportError, ExportReport, export_site, sync_all


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--sync",
        action="store_true",
        help="sync every followed account from Riot first",
    )
    parser.add_argument(
        "--out", default="netlify_site", help="output folder (default: netlify_site)"
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="don't ask Riot for missing timelines; use only what is saved",
    )
    args = parser.parse_args()

    app = create_app()
    pre_notes = ExportReport(out_dir=None)
    if args.sync:
        print("Syncing followed accounts (pauses are Riot's rate limit)...")
        sync_all(app, pre_notes)

    print("Building the snapshot...")
    try:
        report = export_site(app, args.out, fetch_timelines=not args.no_fetch)
    except ExportError as error:
        print(f"Export failed: {error}", file=sys.stderr)
        return 1

    print(f"\nDone: {report.out_dir}")
    print(f"  {report.players} players, {report.games} games")
    print(f"  {report.timelines} timelines included", end="")
    if report.missing_timelines:
        print(f", {report.missing_timelines} missing (their Timeline button says so)")
    else:
        print()
    for note in pre_notes.notes + report.notes:
        print(f"  Note: {note}")
    print("\nUpload: drag that folder onto your site's Deploys page on Netlify.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
