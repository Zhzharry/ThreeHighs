import re
import sys
from pathlib import Path
from uuid import uuid4

from flask import Flask, g, request
from flask_cors import CORS
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from sqlalchemy import inspect

from .api import api_bp
from .config import Config, validate_production_config
from .extensions import db, limiter, migrate
from .repositories import (
    bootstrap_ai_data,
    bootstrap_daily_data,
    bootstrap_reference_data,
    bootstrap_report_data,
    bootstrap_task_alert_data,
    bootstrap_user_data,
)
from .services.demo_store import DemoStore


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.json.ensure_ascii = False
    validate_production_config(app.config)
    # Initialize Windows native runtimes on the main thread before HTTP workers
    # run (OpenBLAS may deadlock in a worker while stdin is blocked on a pipe).
    if sys.platform == "win32" and not app.config.get("MIGRATION_ONLY"):
        from .services.report_files import prepare_runtime
        import scipy.optimize  # noqa: F401
        import shap  # noqa: F401
        import xgboost  # noqa: F401
        prepare_runtime()
    if app.config["TRUST_PROXY_COUNT"] > 0:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=app.config["TRUST_PROXY_COUNT"],
            x_proto=app.config["TRUST_PROXY_COUNT"],
            x_host=app.config["TRUST_PROXY_COUNT"],
        )

    CORS(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=False,
    )
    db.init_app(app)
    limiter.init_app(app)
    from . import models  # noqa: F401

    migrate.init_app(
        app,
        db,
        directory=str(Path(__file__).resolve().parents[1] / "migrations"),
        compare_type=True,
        render_as_batch=app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"),
    )
    app.register_blueprint(api_bp)

    @app.before_request
    def authenticate_request():
        supplied_request_id = request.headers.get("X-Request-ID", "")
        g.request_id = (
            supplied_request_id
            if re.fullmatch(r"[A-Za-z0-9._-]{8,64}", supplied_request_id)
            else uuid4().hex
        )
        if request.method == "OPTIONS":
            return None
        public_paths = {"/api/v1/health", "/api/v1/auth/wechat-login", "/api/v1/auth/admin-login"}
        if request.path in public_paths or request.path.startswith("/api/v1/me/avatar/files/"):
            return None
        is_admin_api = request.path.startswith("/api/v1/admin/")
        if (
            not app.config.get("AUTH_REQUIRED")
            and not is_admin_api
            and not request.headers.get("Authorization")
        ):
            return None
        value = request.headers.get("Authorization", "")
        if not value.startswith("Bearer "):
            return {"code": 40101, "message": "请先登录", "data": None}, 401
        serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="wechat-login")
        try:
            g.identity = serializer.loads(value[7:], max_age=app.config["TOKEN_MAX_AGE_SECONDS"])
        except SignatureExpired:
            return {"code": 40102, "message": "登录已过期，请重新登录", "data": None}, 401
        except BadSignature:
            return {"code": 40103, "message": "登录凭证无效", "data": None}, 401
        if not isinstance(g.identity, dict) or g.identity.get("role") not in ("user", "admin"):
            return {"code": 40103, "message": "登录身份无效", "data": None}, 401
        if (
            g.identity["role"] == "admin"
            and not is_admin_api
            and request.path != "/api/v1/auth/logout"
        ):
            return {"code": 40301, "message": "此接口需要用户身份", "data": None}, 403
        if g.identity.get("role") == "admin":
            from datetime import UTC, datetime
            from .models.user import AdminSession

            sid = g.identity.get("sid")
            session = db.session.get(AdminSession, sid) if sid else None
            if (
                not session
                or session.expires_at <= datetime.now(UTC).replace(tzinfo=None)
                or g.identity.get("username") != app.config["ADMIN_USERNAME"]
            ):
                return {"code": 40103, "message": "管理会话已失效，请重新登录", "data": None}, 401
        if g.identity.get("role") == "user":
            from .models import User, UserConsent

            try:
                user_id = int(g.identity.get("user_id"))
            except (TypeError, ValueError):
                return {"code": 40103, "message": "登录凭证无效", "data": None}, 401
            user = db.session.get(User, user_id)
            if user is None:
                return {"code": 40103, "message": "登录用户不存在", "data": None}, 401
            if int(user.status or 0) != 1:
                return {"code": 40302, "message": "账号已停用，请联系管理员", "data": None}, 403
            token_version = g.identity.get("token_version")
            if token_version is None and app.config["TOKEN_VERSION_REQUIRED"]:
                return {"code": 40103, "message": "登录凭证版本无效", "data": None}, 401
            if token_version is not None and int(token_version) != int(user.token_version or 1):
                return {"code": 40103, "message": "登录凭证已失效，请重新登录", "data": None}, 401
            health_paths = (
                "/api/v1/nutrition",
                "/api/v1/fitness",
                "/api/v1/monitoring",
                "/api/v1/daily-records",
                "/api/v1/daily-tasks",
                "/api/v1/daily-task-templates",
                "/api/v1/meals",
                "/api/v1/trends",
                "/api/v1/predictions",
                "/api/v1/alerts",
                "/api/v1/reports",
                "/api/v1/ai",
            )
            requires_health_consent = request.path == "/api/v1/me/health-profile" or any(
                request.path.startswith(prefix) for prefix in health_paths
            )
            if app.config.get("HEALTH_CONSENT_REQUIRED") and (
                requires_health_consent
                or request.path in ("/api/v1/me/profile", "/api/v1/me/avatar")
            ):
                consent = UserConsent.query.filter_by(user_id=user_id).one_or_none()
                consent_current = bool(
                    consent
                    and consent.health_data_consent
                    and consent.privacy_policy_version == app.config["PRIVACY_POLICY_VERSION"]
                    and consent.user_agreement_version == app.config["USER_AGREEMENT_VERSION"]
                    and consent.health_data_consent_version
                    == app.config["HEALTH_DATA_CONSENT_VERSION"]
                )
                g.hide_health = not consent_current
                if not consent_current and requires_health_consent:
                    return {"code": 40303, "message": "请先完成健康数据授权", "data": None}, 403
        if is_admin_api and g.identity.get("role") != "admin":
            return {"code": 40301, "message": "需要管理员权限", "data": None}, 403
        return None

    @app.before_request
    def validate_json_request():
        if any(isinstance(v, int) and v > 2**63 - 1 for v in (request.view_args or {}).values()):
            return {"code": 40401, "message": "记录不存在", "data": None}, 404
        if request.method not in ("POST", "PUT", "PATCH") or not request.content_length:
            return
        if request.mimetype == "multipart/form-data" and request.path in (
            "/api/v1/me/avatar",
            "/api/v1/reports/upload",
            "/api/v1/fitness/photo",
            "/api/v1/nutrition/label",
        ):
            return
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return {"code": 40001, "message": "请求体必须是 JSON 对象", "data": None}, 400

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Request-ID"] = getattr(g, "request_id", uuid4().hex)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    seed = DemoStore() if app.config["SEED_DEMO"] else None
    with app.app_context():
        Path(app.config["UPLOAD_FOLDER"]).parent.mkdir(parents=True, exist_ok=True)
        if app.config.get("AUTO_CREATE_TABLES"):
            db.create_all()
        # Production never imports the demonstration user into an empty database.
        # Import state belongs to this app/database, not the module singleton.
        if app.config["SEED_DEMO"] and not app.config.get("MIGRATION_ONLY"):
            _bootstrap_demo(app, seed)

    @app.errorhandler(413)
    def file_too_large(_error):
        return {"code": 41301, "message": "上传文件不能超过 10MB", "data": None}, 413

    @app.errorhandler(Exception)
    def unexpected_error(error):
        if isinstance(error, HTTPException):
            return {
                "code": error.code * 100 + 1,
                "message": error.description,
                "data": None,
            }, error.code
        app.logger.exception("Unhandled application error", exc_info=error)
        db.session.rollback()
        return {"code": 50001, "message": "服务器内部错误", "data": None}, 500

    return app


def _bootstrap_demo(app, store):
    """Import legacy demo state only into an empty or recognized demo database."""
    if not app.config.get("DOMAIN_REPOSITORIES_ENABLED"):
        return
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    # The CLI constructs an app before applying migrations. Do not touch an old schema.
    for table, fields in {
        "users": {"unionid", "token_version"},
        "user_consents": {"withdrawn_at"},
        "vital_records": {"demo_fields"},
        "medical_reports": {"extraction_notes"},
        "food_items": {"unit","protein_per_100g","fiber_per_100g","carbs_per_100g"},
    }.items():
        if table not in tables or not fields.issubset(
            {c["name"] for c in inspector.get_columns(table)}
        ):
            return
    if not set(db.metadata.tables).issubset(tables):
        return

    persist = app.config.get("PERSIST_DEMO_STATE")
    loaded = persist and store.load_persisted_state()
    owner = db.session.execute(db.text("SELECT id, openid FROM users ORDER BY id LIMIT 1")).first()
    if owner and (not loaded or owner.id != 1 or owner.openid != "demo-openid"):
        return
    if not loaded and persist:
        store.persist()

    for key, importer in (
        ("reference", bootstrap_reference_data),
        ("user", bootstrap_user_data),
        ("daily", bootstrap_daily_data),
        ("task-alert", bootstrap_task_alert_data),
        ("report", bootstrap_report_data),
        ("ai", bootstrap_ai_data),
    ):
        marker = f"{key}-repositories-v1"
        if not store.domain_migrations.get(marker):
            importer(store)
            store.domain_migrations[marker] = True
            if persist:
                store.persist()
