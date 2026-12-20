import re
from pathlib import Path
from uuid import uuid4

from flask import current_app, g, request, send_from_directory
from flask_restful import Resource

from app.api.common.responses import fail, json_body, success
from app.api.common.identity import current_user_id
from app.repositories import UserRepository
from app.services.demo_store import store
from app.services.data_export import export_user_data


class MeProfileResource(Resource):
    def get(self):
        data = store.get_profile(current_user_id())
        if not data:
            return fail("账号不存在", 40401, 404)
        data["user"]["phone"] = data["user"]["phone_masked"]
        if getattr(g, "hide_health", False):
            data["health_profile"] = None
            data["user"]["age"] = None
        return success(data)

    def put(self):
        payload = json_body()
        if getattr(g, "hide_health", False) and "age" in payload:
            return fail("请先完成健康数据授权", 40303, 403)
        if not all(isinstance(payload.get(k, ""), str) for k in ("nickname", "phone")):
            return fail("昵称及手机号必须为文本")
        if payload.pop("avatar_url", ""):
            return fail("请通过头像上传接口更换头像")
        nickname = payload.get("nickname", "").strip()
        if "nickname" in payload and not 1 <= len(nickname) <= 30:
            return fail("昵称长度必须为1到30个字符")
        phone = str(payload.get("phone", "")).strip()
        if "phone" in payload and phone and not re.fullmatch(r"1[3-9]\d{9}", phone):
            return fail("手机号格式不正确")
        if "age" in payload and payload["age"] is not None:
            try:
                if not re.fullmatch(r"[0-9]{1,3}", str(payload["age"])):
                    return fail("年龄必须是整数")
                age = int(payload["age"])
            except (TypeError, ValueError, OverflowError):
                return fail("年龄必须是整数")
            if not 1 <= age <= 120:
                return fail("年龄超出合理范围")
            payload["age"] = age
        if "nickname" in payload:
            payload["nickname"] = nickname
        if "phone" in payload:
            payload["phone"] = phone
        return success(
            _public_user(store.update_profile(payload, current_user_id())), "个人资料已保存"
        )


def _public_user(data):
    if getattr(g, "hide_health", False):
        data.pop("age", None)
    return data


def _replace_avatar(name):
    user_id = current_user_id()
    previous = store.get_profile(user_id)["user"]["avatar_url"]
    url = f"{request.host_url.rstrip('/')}/api/v1/me/avatar/files/{name}" if name else ""
    user = store.update_profile({"avatar_url": url}, user_id)
    # Only remove server-generated files after the database commit succeeds.
    match = re.search(r"/me/avatar/files/([0-9a-f]{32}\.(?:png|jpe?g|webp))$", previous or "")
    if match:
        try:
            (Path(current_app.config["UPLOAD_FOLDER"]) / "avatars" / match[1]).unlink(
                missing_ok=True
            )
        except OSError:
            current_app.logger.warning("旧头像清理失败")
    return success({"avatar_url": url, "user": _public_user(user)}, "头像已更新")


class MeAvatarResource(Resource):
    def post(self):
        upload = request.files.get("file")
        if not upload:
            return fail("请选择头像图片")
        suffix = Path(upload.filename or "avatar.jpg").suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            return fail("头像仅支持 JPG、PNG 或 WEBP 图片")

        avatar_dir = Path(current_app.config["UPLOAD_FOLDER"]) / "avatars"
        avatar_dir.mkdir(parents=True, exist_ok=True)
        from PIL import Image, ImageOps

        content = upload.stream.read(2 * 1024 * 1024 + 1)
        if len(content) > 2 * 1024 * 1024:
            return fail("头像图片不能超过2MB", 41301, 413)
        from io import BytesIO

        try:
            with Image.open(BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as image:
                if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                    return fail("头像需为不超过1600万像素的静态图片")
                image.thumbnail((512, 512))
                avatar = ImageOps.exif_transpose(image).convert("RGB")
                avatar.info.clear()
        except (OSError, ValueError, Image.DecompressionBombError):
            return fail("头像文件损坏或格式不正确")
        path = avatar_dir / f"{uuid4().hex}.jpg"
        try:
            avatar.save(path, "JPEG", quality=90)
            return _replace_avatar(path.name)
        except Exception:
            path.unlink(missing_ok=True)
            raise

    def delete(self):
        return _replace_avatar("")


class MeAvatarFileResource(Resource):
    def get(self, filename):
        if not re.fullmatch(r"[a-f0-9]{32}\.(?:jpe?g|png|webp)", filename):
            return fail("头像文件不存在", 40401, 404)
        avatar_dir = Path(current_app.config["UPLOAD_FOLDER"]) / "avatars"
        return send_from_directory(avatar_dir, filename)


class MeHealthProfileResource(Resource):
    def put(self):
        payload = json_body()
        if payload.get("gender", "") not in ("", "男", "女", "其他"):
            return fail("性别无效")
        for field in ("medical_history", "medications", "medication", "disease_type"):
            value = payload.get(field, "")
            if not isinstance(value, str) or len(value) > (
                100 if field == "disease_type" else 1000
            ):
                return fail(f"{field} 文本格式或长度无效")
        types = payload.get("chronic_types", [])
        if not isinstance(types, list) or any(
            x not in ("hypertension", "diabetes", "hyperlipidemia") for x in types
        ):
            return fail("三高类型无效")
        if "chronic_types" in payload:
            payload["chronic_types"] = list(dict.fromkeys(types))
            payload.pop("disease_type", None)
        ranges = {"age": (1, 120), "height_cm": (80, 240), "weight_kg": (20, 300)}
        for field, (minimum, maximum) in ranges.items():
            if field in payload and payload[field] is not None:
                try:
                    if isinstance(payload[field], bool):
                        return fail("数值格式无效")
                    value = float(payload[field])
                except (TypeError, ValueError, OverflowError):
                    return {"code": 40001, "message": f"{field} 必须是数字", "data": None}, 400
                if not minimum <= value <= maximum:
                    return {"code": 40001, "message": f"{field} 超出合理范围", "data": None}, 400
                if field == "age" and not value.is_integer():
                    return fail("年龄必须是整数")
                payload[field] = int(value) if field == "age" else round(value, 2)
        return success(store.update_health_profile(payload, current_user_id()))


class MeSettingsResource(Resource):
    def get(self):
        return success(store.get_settings(current_user_id()))

    def put(self):
        payload = json_body()
        for field in ("alert_push_enabled", "daily_record_reminder_enabled"):
            if field in payload and not isinstance(payload[field], bool):
                return {"code": 40001, "message": f"{field} 必须是布尔值", "data": None}, 400
        reminder_time = payload.get("daily_record_reminder_time")
        if reminder_time is not None and not re.fullmatch(
            r"(?:[01]\d|2[0-3]):[0-5]\d", str(reminder_time)
        ):
            return {"code": 40001, "message": "提醒时间格式必须为 HH:mm", "data": None}, 400
        return success(store.update_settings(payload, current_user_id()))


def _consent_versions():
    return {
        "privacy_policy": current_app.config["PRIVACY_POLICY_VERSION"],
        "user_agreement": current_app.config["USER_AGREEMENT_VERSION"],
        "health_data_consent": current_app.config["HEALTH_DATA_CONSENT_VERSION"],
    }


class MeConsentsResource(Resource):
    def get(self):
        return success(UserRepository.get_consents(current_user_id(), _consent_versions()))

    def put(self):
        payload = json_body()
        required = ("privacy_policy_accepted", "user_agreement_accepted", "health_data_consent")
        for field in required:
            if payload.get(field) is not True:
                return fail("请阅读并同意用户协议、隐私政策和健康数据处理授权")
        return success(
            UserRepository.accept_consents(current_user_id(), _consent_versions()),
            "授权记录已保存",
        )


class MeConsentWithdrawalResource(Resource):
    def post(self):
        payload = json_body()
        if payload.get("confirmation") != "撤回授权":
            return fail("请明确确认撤回健康数据授权")
        return success(
            UserRepository.withdraw_health_consent(current_user_id(), _consent_versions()),
            "健康数据授权已撤回",
        )


class MeDataExportResource(Resource):
    def get(self):
        data = export_user_data(current_user_id())
        if data is None:
            return fail("用户不存在", 40401, 404)
        return success(data, "个人数据副本已生成")
