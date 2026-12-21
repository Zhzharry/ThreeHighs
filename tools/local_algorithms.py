"""Local algorithm preview on loopback only, separate from the Docker data."""

import secrets
import sys
from pathlib import Path

from flask import Flask, send_from_directory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))

from app import create_app
from app.config import Config

data = root / "backend" / "storage" / "algorithm-preview"
data.mkdir(parents=True, exist_ok=True)


class Local(Config):
    APP_ENV = "development"
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + (data / "preview.sqlite").as_posix()
    UPLOAD_FOLDER = str(data / "uploads")
    AUTO_CREATE_TABLES = DOMAIN_REPOSITORIES_ENABLED = True
    HEALTH_CONSENT_REQUIRED = AUTH_REQUIRED = TOKEN_VERSION_REQUIRED = True
    SECRET_KEY = secrets.token_hex(32)
    ADMIN_PASSWORD_HASH = ""
    ADMIN_PASSWORD = secrets.token_hex(24)
    WECHAT_LOGIN_MODE = "mock"
    WECHAT_MOCK_OPENID = "algorithm-preview"
    SEED_DEMO = PERSIST_DEMO_STATE = False
    RATELIMIT_STORAGE_URI = "memory://"
    CORS_ORIGINS = ["http://127.0.0.1:18013"]


api = create_app(Local)
app = Flask(__name__, static_folder=None)
preview = root / "frontend" / "preview"


@app.get("/")
@app.get("/<name>")
def page(name="index.html"):
    if name.endswith((".html", ".js", ".css")):
        return send_from_directory(preview, name)
    return "", 404


static_app = app.wsgi_app


def route(environ, start_response):
    if environ["PATH_INFO"].startswith("/api/"):
        return api(environ, start_response)
    return static_app(environ, start_response)


app.wsgi_app = route


if __name__ == "__main__":
    import threading
    import requests
    from werkzeug.serving import make_server

    with make_server("127.0.0.1", 18013, app, threaded=True) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with requests.Session() as session:
                session.trust_env = False
                for path in (
                    "/",
                    "/app.js",
                    "/common.js",
                    "/styles.css",
                    "/api/v1/health",
                ):
                    res = session.get("http://127.0.0.1:18013" + path, timeout=5)
                    res.raise_for_status()
                    if (
                        path.endswith("health")
                        and res.json()["data"]["status"] != "ready"
                    ):
                        raise RuntimeError("后端暂未就绪")
            print(
                "页面和 API 自检已通过。http://127.0.0.1:18013/ 仅使用测试数据。按 Ctrl+C 停止。",
                flush=True,
            )
            worker.join()
        finally:
            server.shutdown()
