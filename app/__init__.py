from pathlib import Path

from flask import Flask

from app.config import Config
from app.services.account_store import AccountStore
from app.services.match_store import MatchStore


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    accounts_file = app.config.get("ACCOUNTS_FILE") or (
        Path(app.instance_path) / "tracked_accounts.json"
    )
    app.extensions["account_store"] = AccountStore(
        accounts_file, app.config.get("TRACKED_ACCOUNTS", [])
    )
    app.extensions["match_store"] = MatchStore(
        app.config.get("MATCHES_DIR") or Path(app.instance_path)
    )

    from app.controllers.accounts_controller import accounts_api
    from app.controllers.main_controller import main
    from app.controllers.matches_controller import matches_api

    app.register_blueprint(main)
    app.register_blueprint(accounts_api)
    app.register_blueprint(matches_api)
    return app
