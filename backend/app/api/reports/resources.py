from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from app.repositories import ReportRepository
from datetime import date
from pathlib import Path
from uuid import uuid4

from flask import current_app, g, request
from flask_restful import Resource
from werkzeug.exceptions import RequestEntityTooLarge

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, pagination_args, success
from app.extensions import db
from app.services.demo_store import today_str, store
from app.services.report_files import (
    FORMATS,
    ReportError,
    managed_path,
    read_bytes,
    upload_root,
    validate_upload,
)
from app.services.report_indicators import validate_items


class UserReportResource(Resource):
    def dispatch_request(self, *args, **kwargs):
        identity = getattr(g, "identity", None)
        if identity is not None and identity.get("role") != "user":
            return fail("请使用用户账号访问报告", 40301, 403)
        if kwargs.get("report_id", 0) > 2**63 - 1:
            return fail("报告不存在", 40401, 404)
        try:
            return super().dispatch_request(*args, **kwargs)
        except RequestEntityTooLarge:
            return fail("上传文件过大", 41301, 413)
        except ReportError as exc:
            return fail(str(exc))


def _result(data, message="success"):
    if data is None:
        return fail("报告不存在", 40401, 404)
    if data is False:
        return fail("当前报告状态不允许此操作，请刷新后重试", 40901, 409)
    return success(data, message)


def _payload():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ReportError("请提交 JSON 对象")
    return body


class ReportUploadResource(UserReportResource):
    def post(self):
        upload = request.files.get("file")
        if not upload or len(request.files.getlist("file")) != 1:
            return fail("请上传一份图片或 PDF 文件")
        name = Path(upload.filename.replace("\\", "/")).name.strip()
        suffix = Path(name).suffix.lower()
        if suffix not in FORMATS or len(name) > 255 or not name.isprintable():
            return fail("文件名无效，仅支持 JPG、PNG、WEBP 或 PDF 文件")
        file_type = "pdf" if suffix == ".pdf" else "image"
        source = request.form.get("source", file_type)
        if source not in ("pdf", "image", "camera", "album", "manual"):
            return fail("不支持该上传来源")
        report_date = request.form.get("report_date", today_str())
        try:
            if date.fromisoformat(report_date).isoformat() != report_date:
                raise ValueError
        except ValueError:
            return fail("报告日期需为有效的 YYYY-MM-DD")
        if report_date > today_str():
            return fail("体检日期不能晚于今天")
        content = read_bytes(upload.stream)
        validate_upload(content, suffix)
        from hashlib import sha256
        from app.models import MedicalReport

        digest = sha256(content).hexdigest()
        previous = MedicalReport.query.filter_by(
            user_id=current_user_id(), ocr_doc_id=digest
        ).first()
        if previous and request.form.get("duplicate") == "reject":
            return fail("相同报告已经上传，请查看上传历史", 40901, 409)
        root = upload_root()
        path = root / f"{uuid4().hex}{suffix}"
        created = False
        try:
            root.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                created = True
                stream.write(content)
            return success(
                store.upload_report(
                    file_name=name,
                    digest=digest,
                    file_type=file_type,
                    source=source,
                    report_date=report_date,
                    file_url=str(path),
                    user_id=current_user_id(),
                )
            )
        except Exception:
            db.session.rollback()
            if created:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    current_app.logger.error("Report upload rollback cleanup failed")
            return fail("报告保存失败，请重试", 50001, 500)


_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="report")
_slots = BoundedSemaphore(3)


def _worker(app, fn, args):
    try:
        with app.app_context():
            fn(*args)
    finally:
        _slots.release()


class ReportRecognizeResource(UserReportResource):
    def post(self, report_id):
        if request.args.get("background") != "1":
            return _result(store.start_recognition(report_id, current_user_id()))
        if not _slots.acquire(False):
            return fail("识别队列繁忙，请稍后重试", 42901, 429)
        scheduled = False

        def enqueue(fn, *args):
            nonlocal scheduled
            _pool.submit(_worker, current_app._get_current_object(), fn, args)
            scheduled = True

        try:
            return _result(
                ReportRepository.start(report_id, current_user_id(), submit=enqueue)
            )
        finally:
            if not scheduled:
                _slots.release()


class ReportProgressResource(UserReportResource):
    def get(self, report_id):
        ReportRepository.recover(report_id, current_user_id())
        return _result(store.report_progress(report_id, current_user_id()))


class ReportDetailResource(UserReportResource):
    def get(self, report_id):
        ReportRepository.recover(report_id, current_user_id())
        return _result(store.report_detail(report_id, current_user_id()))

    def patch(self, report_id):
        payload = _payload()
        if payload.get("action") != "confirm":
            return fail("仅支持 action=confirm")
        note = payload.get("review_note", "")
        if not isinstance(note, str) or len(note) > 500:
            return fail("备注应为 500 字以内的文本")
        return _result(
            store.confirm_report(report_id, note.strip(), current_user_id()),
            "报告已确认",
        )

    def delete(self, report_id):
        data = store.delete_report(report_id, current_user_id())
        if data is None:
            return fail("报告不存在", 40401, 404)
        try:
            path = managed_path(data.get("file_url"))
            if path:
                path.unlink(missing_ok=True)
        except OSError:
            current_app.logger.error("Report %s file cleanup failed", report_id)
            return fail("报告记录已删除，但文件清理失败", 50001, 500)
        return success(True, "报告已删除")


class ReportIndicatorsResource(UserReportResource):
    def get(self, report_id):
        user_id = current_user_id()
        if store.report_detail(report_id, user_id) is None:
            return fail("报告不存在", 40401, 404)
        return success(store.report_indicators(report_id, user_id))

    def put(self, report_id):
        items = validate_items(_payload().get("items"))
        return _result(
            store.update_report_indicators(report_id, items, current_user_id()),
            "指标已保存",
        )


class ReportHistoryResource(UserReportResource):
    def get(self):
        page, page_size = pagination_args(default_page_size=10)
        from app.repositories import ReportRepository

        day = request.args.get("date")
        try:
            day = date.fromisoformat(day) if day else None
        except ValueError:
            return fail("请核对日期")
        return success(
            ReportRepository.history(
                page,
                page_size,
                current_user_id(),
                day,
                request.args.get("q", "").strip()[:100],
            )
        )


class OriginalResource(UserReportResource):
    def get(self, report_id):
        from flask import send_file
        from app.repositories import ReportRepository

        row = ReportRepository.get(report_id, current_user_id())
        path = managed_path(row.file_url) if row else None
        if not path or not path.is_file():
            return fail("报告原件不存在", 40401, 404)
        result = send_file(
            path,
            as_attachment=True,
            download_name="report" + path.suffix,
            conditional=False,
            etag=False,
        )
        result.headers["Cache-Control"] = "private, no-store"
        result.headers["X-Content-Type-Options"] = "nosniff"
        return result
