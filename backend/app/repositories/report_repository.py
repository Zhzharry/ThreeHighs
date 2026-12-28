from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import uuid4
from app.models import ReportJob
from decimal import Decimal

from flask import current_app
from flask_restful import abort

from app.extensions import db
from app.services.report_files import ReportError, read_report
from app.services.report_indicators import extract_indicators, validate_items
from app.models import HealthAlert, MedicalReport, ReportIndicator, User


def _now():
    return datetime.now().replace(microsecond=0)


def _date(value):
    return (
        value
        if isinstance(value, date)
        else datetime.strptime(str(value), "%Y-%m-%d").date()
    )


def _datetime(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return datetime.fromisoformat(str(value)).replace(tzinfo=None) if value else None


def _number(value):
    return float(value) if isinstance(value, Decimal) else value


def _sync_report_alert(row):
    # Rebuild in the same transaction as confirmation, rejection and deletion.
    HealthAlert.query.filter_by(
        user_id=row.user_id, source_type="report", source_id=row.id
    ).delete(synchronize_session=False)
    if row.status != "completed":
        return
    marked = (
        ReportIndicator.query.filter_by(user_id=row.user_id, report_id=row.id)
        .filter(ReportIndicator.result_status.in_(("high", "low", "abnormal")))
        .order_by(ReportIndicator.id)
        .all()
    )
    if not marked:
        return
    labels = {"low": "偏低", "high": "偏高", "abnormal": "异常"}
    parts = [
        f"{item.indicator_name} {item.value} {item.unit or ''}（{labels[item.result_status]}）"
        for item in marked[:4]
    ]
    text = "、".join(parts)
    if len(marked) > 4:
        text += f" 等 {len(marked)} 项"
    db.session.add(
        HealthAlert(
            user_id=row.user_id,
            record_date=row.report_date,
            alert_type="report",
            source_type="report",
            source_id=row.id,
            title="体检报告有异常标记",
            content=text,
            description=f"{text}。请对照原报告，与医生核实。",
            risk_level="high"
            if any(item.risk_level == "high" for item in marked)
            else "medium",
            created_at=_now(),
            is_read=False,
        )
    )


class ReportRepository:
    @staticmethod
    def detail(row):
        return {
            "id": row.id,
            "file_name": row.file_name,
            "file_type": row.file_type,
            "report_date": row.report_date.isoformat(),
            "status": row.status,
            "progress": row.progress,
            "extraction_notes": row.extraction_notes or [],
            "confidence": _number(row.confidence),
            "summary": row.summary or "",
            "created_at": row.uploaded_at.isoformat(),
        }

    @staticmethod
    def get(report_id, user_id=1):
        return MedicalReport.query.filter_by(
            id=report_id, user_id=user_id
        ).one_or_none()

    @classmethod
    def upload(
        cls, file_name, file_type, source, report_date, file_url, user_id=1, digest=None
    ):
        row = MedicalReport(
            user_id=user_id,
            file_name=file_name,
            file_type=file_type,
            file_url=file_url,
            ocr_doc_id=digest,
            source=source or file_type,
            report_date=_date(report_date),
            status="uploaded",
            progress=0,
            uploaded_at=_now(),
        )
        db.session.add(row)
        db.session.flush()
        result = {
            "report_id": row.id,
            "file_name": row.file_name,
            "file_type": row.file_type,
            "status": row.status,
            "progress": row.progress,
        }
        db.session.commit()
        return result

    @staticmethod
    def _claim(report_id, user_id, allowed, expected_token=None, **changes):
        # Conditional update prevents two workers from starting or confirming the same report.
        query = MedicalReport.query.filter_by(id=report_id, user_id=user_id)
        guarded = query
        if expected_token:
            guarded = query.filter(
                db.session.query(ReportJob)
                .filter_by(report_id=report_id, token=expected_token)
                .exists()
            )
        changed = guarded.filter(MedicalReport.status.in_(allowed)).update(
            changes, synchronize_session=False
        )
        if not changed:
            db.session.rollback()
            return False if query.first() else None
        return query.populate_existing().one()

    @classmethod
    def recover(cls, report_id, user_id):
        job = db.session.get(ReportJob, report_id)
        if job and job.started_at < _now() - timedelta(minutes=5):
            if cls._claim(
                report_id,
                user_id,
                ("recognizing", "extracting"),
                expected_token=job.token,
                status="failed",
                progress=100,
                summary="任务超时，请重试",
            ):
                db.session.delete(job)
                db.session.commit()

    @classmethod
    def start(cls, report_id, user_id=1, submit=None):
        cls.recover(report_id, user_id)
        row = cls._claim(
            report_id,
            user_id,
            ("uploaded", "failed"),
            status="recognizing",
            progress=10,
            extraction_notes=None,
            confidence=None,
            summary="正在读取报告",
        )
        if not row:
            return row
        token = uuid4().hex
        db.session.merge(ReportJob(report_id=report_id, token=token, started_at=_now()))
        file_url, file_type = row.file_url, row.file_type
        db.session.commit()
        args = (report_id, user_id, token, file_url, file_type)
        if submit:
            submit(cls.process, *args)
            return dict(
                report_id=report_id,
                status="recognizing",
                progress=10,
                message="已启动后台识别",
            )
        return cls.process(*args)

    @classmethod
    def process(cls, report_id, user_id, token, file_url, file_type):
        try:

            def on_page(completed, total):
                active = cls._claim(
                    report_id,
                    user_id,
                    ("recognizing",),
                    expected_token=token,
                    progress=10 + int(60 * completed / total),
                    summary=f"已处理 {completed}/{total} 页，正在读取下一页",
                )
                if not active:
                    raise ReportError("识别已终止")
                db.session.commit()

            text, confidence, notes = read_report(file_url, file_type, on_page=on_page)
            row = cls._claim(
                report_id,
                user_id,
                ("recognizing",),
                expected_token=token,
                status="extracting",
                progress=70,
                summary="正在提取关键指标",
            )
            if not row:
                return row
            db.session.commit()
            items = extract_indicators(text)
            row = cls._claim(
                report_id,
                user_id,
                ("extracting",),
                expected_token=token,
                status="review_pending",
                progress=100,
                confidence=confidence,
                extraction_notes=notes,
                summary=f"已提取 {len(items)} 项，请对照原报告核对数值、单位和异常标记",
            )
            if not row:
                return row
            cls.replace_indicators(report_id, items, user_id, commit=False)
            db.session.commit()
        except Exception as error:
            db.session.rollback()
            if isinstance(error, ReportError):
                message = str(error)
            else:
                current_app.logger.warning(
                    "Report recognition failed (%s)", type(error).__name__
                )
                message = "本地识别失败，请重试或手动录入"
            row = cls._claim(
                report_id,
                user_id,
                ("recognizing", "extracting"),
                expected_token=token,
                status="failed",
                progress=100,
                summary=message,
                confidence=None,
            )
            if not row:
                return row
            db.session.commit()
        ReportJob.query.filter_by(report_id=report_id, token=token).delete()
        db.session.commit()
        return cls.progress(report_id, user_id)

    @classmethod
    def progress(cls, report_id, user_id=1):
        row = cls.get(report_id, user_id)
        if not row:
            return None
        return {
            "report_id": row.id,
            "status": row.status,
            "progress": row.progress,
            "extraction_notes": row.extraction_notes or [],
            "message": row.summary
            or ("等待开始识别" if row.status == "uploaded" else row.status),
        }

    @classmethod
    def history(cls, page, page_size, user_id=1, day=None, keyword=""):
        q = MedicalReport.query.filter_by(user_id=user_id)
        if day:
            q = q.filter_by(report_date=day)
        if keyword:
            q = q.filter(MedicalReport.file_name.contains(keyword, autoescape=True))
        total = q.count()
        rows = (
            q.order_by(MedicalReport.uploaded_at.desc(), MedicalReport.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return {
            "items": [
                {
                    "id": r.id,
                    "file_name": r.file_name,
                    "report_date": r.report_date.isoformat(),
                    "status": r.status,
                    "summary": r.summary or "",
                }
                for r in rows
            ],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @staticmethod
    def indicators(report_id, user_id=1):
        rows = (
            ReportIndicator.query.filter_by(report_id=report_id, user_id=user_id)
            .order_by(ReportIndicator.id)
            .all()
        )
        return [
            {
                "id": r.id,
                "report_id": r.report_id,
                "user_id": r.user_id,
                "indicator_name": r.indicator_name,
                "indicator_code": r.indicator_code,
                "value": r.value,
                "unit": r.unit,
                "reference_range": r.reference_range,
                "status": r.result_status,
                "result_status": r.result_status,
                "risk_level": r.risk_level,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]

    @classmethod
    def replace_indicators(cls, report_id, items, user_id=1, commit=True):
        ReportIndicator.query.filter_by(report_id=report_id, user_id=user_id).delete()
        now = _now()
        for item in items:
            db.session.add(
                ReportIndicator(
                    report_id=report_id,
                    user_id=user_id,
                    indicator_name=item["indicator_name"],
                    indicator_code=item.get("indicator_code"),
                    value=str(item["value"]),
                    unit=item.get("unit"),
                    reference_range=item.get("reference_range"),
                    result_status=item.get(
                        "result_status", item.get("status", "normal")
                    ),
                    risk_level=item.get("risk_level", "low"),
                    created_at=now,
                )
            )
        if commit:
            db.session.commit()

    @classmethod
    def update_indicators(cls, report_id, items, user_id=1):
        row = cls._claim(
            report_id,
            user_id,
            ("uploaded", "review_pending", "failed", "rejected"),
            status="review_pending",
            progress=100,
            confidence=None,
            reviewed_at=None,
            reviewed_by=None,
            review_note=None,
            summary="已保存人工录入的指标，等待确认",
        )
        if not row:
            return row
        cls.replace_indicators(report_id, items, user_id, commit=False)
        db.session.commit()
        return cls.indicators(report_id, user_id)

    @classmethod
    def confirm(cls, report_id, note="", user_id=1):
        row = cls._claim(
            report_id,
            user_id,
            ("review_pending",),
            status="completed",
            progress=100,
            review_note=note,
            reviewed_at=_now(),
            summary=note or "报告指标已确认",
        )
        if not row:
            return row
        indicators = ReportIndicator.query.filter_by(
            report_id=report_id, user_id=user_id
        )
        if (
            not indicators.first()
            or indicators.filter_by(result_status="unknown").first()
        ):
            db.session.rollback()
            return False
        _sync_report_alert(row)
        db.session.commit()
        return cls.detail(row)

    @classmethod
    def delete(cls, report_id, user_id=1):
        row = (
            MedicalReport.query.filter_by(id=report_id, user_id=user_id)
            .with_for_update()
            .one_or_none()
        )
        if not row:
            return None
        ReportJob.query.filter_by(report_id=report_id).delete()
        result = {"file_url": row.file_url}
        HealthAlert.query.filter_by(
            user_id=user_id, source_type="report", source_id=row.id
        ).delete()
        ReportIndicator.query.filter_by(report_id=report_id, user_id=user_id).delete()
        db.session.delete(row)
        db.session.commit()
        return result

    @classmethod
    def review(cls, report_id, payload, commit=True):
        row = (
            MedicalReport.query.filter_by(id=report_id).with_for_update().one_or_none()
        )
        if not row:
            return None
        if row.status != "review_pending":
            abort(409, code=40901, message="仅能审核待复核报告", data=None)
        if "indicators" in payload:
            try:
                items = validate_items(payload["indicators"])
            except ReportError as exc:
                abort(400, code=40001, message=str(exc), data=None)
            cls.replace_indicators(row.id, items, row.user_id, commit=False)
            row.confidence = None
        if not ReportIndicator.query.filter_by(
            report_id=row.id, user_id=row.user_id
        ).first():
            abort(409, code=40901, message="尚无可审核的指标", data=None)
        if (
            payload.get("status", "completed") == "completed"
            and ReportIndicator.query.filter_by(
                report_id=row.id, result_status="unknown"
            ).first()
        ):
            abort(409, code=40901, message="请先核对未判定的指标", data=None)
        row.status = payload.get("status", "completed")
        row.progress = 100
        row.review_note = payload.get("review_note", "")
        row.reviewed_at = _now()
        row.summary = (
            row.review_note
            or {
                "completed": "报告已复核",
                "rejected": "请修正指标",
                "review_pending": "等待复核",
            }[row.status]
        )
        _sync_report_alert(row)
        if commit:
            db.session.commit()
        return {
            "report_id": row.id,
            "status": row.status,
            "reviewed_at": row.reviewed_at.isoformat(),
        }

    @classmethod
    def batch_review(cls, ids, status, note=""):
        pending = {
            r.id
            for r in MedicalReport.query.filter(
                MedicalReport.id.in_(ids), MedicalReport.status == "review_pending"
            )
            .order_by(MedicalReport.id)
            .with_for_update()
            .all()
        }
        done = [
            item
            for item in dict.fromkeys(ids)
            if item in pending
            and cls.review(item, {"status": status, "review_note": note}, commit=False)
        ]
        db.session.commit()
        return {
            "requested_count": len(ids),
            "processed_count": len(done),
            "processed_ids": done,
            "missing_ids": [x for x in ids if x not in done],
        }

    @staticmethod
    def admin_list(page, page_size, status=None):
        q = db.session.query(MedicalReport, User).join(
            User, User.id == MedicalReport.user_id
        )
        if status:
            q = q.filter(MedicalReport.status == status)
        total = q.count()
        rows = (
            q.order_by(MedicalReport.uploaded_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return {
            "items": [
                {
                    "id": r.id,
                    "user_name": u.username,
                    "file_name": r.file_name,
                    "status": r.status,
                    "confidence": _number(r.confidence),
                    "summary": r.summary or "",
                    "created_at": r.uploaded_at.isoformat(),
                }
                for r, u in rows
            ],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @staticmethod
    def pending_count():
        return MedicalReport.query.filter_by(status="review_pending").count()


def bootstrap_report_data(store):
    # Never import the built-in fictitious example as a user's medical record.
    owners = {}
    for s in store.reports.values():
        if s.get("file_url") == "/storage/uploads/demo-report.pdf":
            continue
        owners[s["id"]] = s.get("user_id", 1)
        db.session.merge(
            MedicalReport(
                id=s["id"],
                user_id=s.get("user_id", 1),
                file_name=s["file_name"],
                file_type=s["file_type"],
                file_url=s.get("file_url"),
                source=s.get("source", s["file_type"]),
                report_date=_date(s.get("report_date") or date.today()),
                status=s.get("status", "uploaded"),
                confidence=s.get("confidence"),
                progress=s.get("progress", 0),
                summary=s.get("summary", ""),
                review_note=s.get("review_note", ""),
                uploaded_at=_datetime(s.get("uploaded_at") or s.get("created_at"))
                or _now(),
                reviewed_at=_datetime(s.get("reviewed_at")),
            )
        )
    db.session.flush()
    for report_id, items in store.indicators_by_report_id.items():
        owner = owners.get(int(report_id))
        if owner is None:
            continue
        for s in items:
            if s.get("user_id", owner) != owner:
                continue
            db.session.merge(
                ReportIndicator(
                    id=s["id"],
                    report_id=int(report_id),
                    user_id=owner,
                    indicator_name=s["indicator_name"],
                    indicator_code=s.get("indicator_code"),
                    value=str(s["value"]),
                    unit=s.get("unit"),
                    reference_range=s.get("reference_range"),
                    result_status=s.get("result_status", s.get("status", "normal")),
                    risk_level=s.get("risk_level", "low"),
                    created_at=_datetime(s.get("created_at")) or _now(),
                )
            )
    db.session.commit()
