from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from .auth import auth, create_user_command, init_auth, prevent_api_caching, protect_csrf
from .books import books
from .circulation import circulation
from .db import close_db, init_db
from .digital import seed_digital_command
from .seed import seed_command


FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
VENDOR_FILES = {
    "angular.min.js": "angular",
    "angular-route.min.js": "angular-route",
    "bootstrap-reboot.min.css": "bootstrap/dist/css",
}


def create_app(config=None):
    app = Flask(
        __name__,
        instance_path=str(Path(__file__).resolve().parents[1] / "instance"),
        static_folder=str(FRONTEND_DIR / "assets"),
        static_url_path="/assets",
    )
    app.config.from_mapping(
        DATABASE=str(Path(app.instance_path) / "library.sqlite3"),
        MAX_CONTENT_LENGTH=16 * 1024,
        CORS_ORIGINS=[r"^https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$"],
        SESSION_COOKIE_NAME="library_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_REFRESH_EACH_REQUEST=False,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )
    app.config.from_prefixed_env(prefix="LIBRARY")
    if config is not None:
        app.config.update(config)

    Path(app.config["DATABASE"]).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_auth()
        init_db()

    CORS(app, resources={r"/api/.*": {"origins": app.config["CORS_ORIGINS"]}})
    app.before_request(protect_csrf)
    app.after_request(prevent_api_caching)
    app.register_blueprint(auth, url_prefix="/api")
    app.register_blueprint(books, url_prefix="/api")
    app.register_blueprint(circulation, url_prefix="/api")
    app.cli.add_command(create_user_command)
    app.cli.add_command(seed_command)
    app.cli.add_command(seed_digital_command)

    @app.errorhandler(HTTPException)
    def json_error(error):
        response = error.get_response()
        response.set_data(app.json.dumps({"error": error.description}))
        response.mimetype = "application/json"
        return response

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/vendor/<filename>")
    def vendor_file(filename):
        package = VENDOR_FILES.get(filename)
        if package is None:
            abort(404)
        return send_from_directory(FRONTEND_DIR / "node_modules" / package, filename)

    return app
