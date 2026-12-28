"""Local algorithm preview on loopback only, separate from the Docker data."""

import secrets
import socket
import tempfile
import os
import sys
from pathlib import Path

from flask import Flask, send_from_directory
from werkzeug.serving import ThreadedWSGIServer

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))

from app import create_app
from app.config import Config

data = root / "backend" / "storage" / "algorithm-preview-v20"
if __name__ == "__main__" and "--check" in sys.argv:
    scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    data = Path(scratch.name)
data.mkdir(parents=True, exist_ok=True)


class Local(Config):
    APP_ENV = "development"
    DEEPSEEK_API_KEY = (
        os.getenv("DEEPSEEK_API_KEY", "").strip() if "--cloud" in sys.argv else ""
    )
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
    CORS_ORIGINS = ["http://127.0.0.1:46813"]


class PreviewServer(ThreadedWSGIServer):
    """Both launchers share a port. Only one can own it at a time."""

    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            super().server_bind()
        except OSError:
            print(
                f"无法绑定本机端口 {self.port}。若另一个预览窗口仍在运行，请先在该窗口按 Ctrl+C 停止。",
                file=sys.stderr,
            )
            raise


api = create_app(Local)
mode = "deepseek" if Local.DEEPSEEK_API_KEY else "local"


@api.after_request
def identify_preview(response):
    response.headers["X-Preview-Mode"] = mode
    return response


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

    if "--cloud" in sys.argv and not Local.DEEPSEEK_API_KEY:
        raise SystemExit("请先在后端环境中配置 DEEPSEEK_API_KEY")
    with PreviewServer(
        "127.0.0.1", 0 if "--check" in sys.argv else 46813, app
    ) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with requests.Session() as session:
                session.trust_env = False
                for path in (
                    "/",
                    "/app.js",
                    "/review.js",
                    "/nutrition.js",
                    "/monitoring.js",
                    "/fitness.js",
                    "/common.js",
                    "/styles.css",
                    "/api/v1/health",
                ):
                    res = session.get(base + path, timeout=5)
                    res.raise_for_status()
                    if path.endswith("health") and (
                        res.json()["data"]["status"] != "ready"
                        or res.headers.get("X-Preview-Mode") != mode
                    ):
                        raise RuntimeError("后端暂未就绪")
            print(
                "已加载 DeepSeek 配置，可在 AI 页开启智能对话，个人记录需单独选择。"
                if mode == "deepseek"
                else "本地预览模式，DeepSeek 关闭。",
                flush=True,
            )
            print(
                f"页面和 API 自检已通过。{base}/ "
                + (
                    "仅自检"
                    if "--check" in sys.argv
                    else "仅使用测试数据。按 Ctrl+C 停止。"
                ),
                flush=True,
            )
            if "--check" not in sys.argv:
                worker.join()
        finally:
            server.shutdown()
