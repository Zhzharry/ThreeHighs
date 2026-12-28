"""Remove only the authenticated user's data, after explicit confirmation."""

import re
from pathlib import Path

from flask import current_app, g, request
from flask_restful import Resource

from app import models as m
from app.api.common.identity import current_user_id
from app.api.common.responses import fail, success
from app.extensions import db
from app.services.report_files import managed_path


class AccountResource(Resource):
    def delete(self):
        data = request.get_json(silent=True)
        if not getattr(g, "identity", None) or g.identity.get("role") != "user":
            return fail("请先登录", 40101, 401)
        if not isinstance(data, dict) or data.get("confirmation") != "永久注销":
            return fail("请输入永久注销")
        uid = current_user_id()
        u = m.User.query.filter_by(id=uid, role="user").with_for_update().first()
        if not u or u.status != 1:
            return fail("账号不可用", 40302, 403)
        if current_app.config.get("WECHAT_LOGIN_MODE") == "mock" and not (
            current_app.testing or current_app.config.get("ALLOW_TEST_CLOSURE")
        ):
            return fail("共享演示账号不能注销", 40301, 403)
        m.ReportJob.query.filter(
            m.ReportJob.report_id.in_(
                db.select(m.MedicalReport.id).where(m.MedicalReport.user_id == uid)
            )
        ).delete(synchronize_session=False)
        files = [
            managed_path(r.file_url)
            for r in m.MedicalReport.query.filter_by(user_id=uid)
        ]
        match = re.search(r"/me/avatar/files/([0-9a-f]{32}\.jpg)$", u.avatar_url or "")
        if match:
            files.append(
                Path(current_app.config["UPLOAD_FOLDER"]) / "avatars" / match[1]
            )
        m.DailyTask.query.filter_by(user_id=uid).delete()
        ids = db.select(m.DailyTaskTemplate.id).where(
            m.DailyTaskTemplate.user_id == uid
        )
        m.DailyTaskTemplateItem.query.filter(
            m.DailyTaskTemplateItem.template_id.in_(ids)
        ).delete(synchronize_session=False)
        for model in (
            m.DailyTaskTemplate,
            m.MealRecord,
            m.VitalRecord,
            m.HealthAlert,
            m.DailyRecord,
            m.ReportIndicator,
            m.MedicalReport,
            m.Workout,
            m.WorkoutPlan,
            m.AiMessage,
            m.AiConversation,
            m.WeightGoal,
            m.BodyMeasurement,
            m.BodyDetail,
            m.EnergyLog,
            m.MealTemplate,
            m.HealthReading,
            m.HealthProfile,
            m.UserConsent,
            m.UserSettings,
            m.UserLoginEvent,
        ):
            model.query.filter_by(user_id=uid).delete(synchronize_session=False)
        # Retain an anonymous disabled id so stale credentials cannot map to another person.
        u.openid = u.unionid = u.phone = u.avatar_url = u.last_login_at = None
        u.status = 0
        u.username = "已注销"
        u.token_version += 1
        u.login_count = 0
        db.session.commit()
        failed = 0
        for path in files:
            if path:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    failed += 1
                    current_app.logger.error(
                        "Account file cleanup failed: %s", path.name
                    )
        return success(dict(closed=True, pending_files=failed))
