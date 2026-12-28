"""Combine user-entered readings with read-only daily and laboratory observations."""

import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from unicodedata import normalize

from flask import request
from flask_restful import Resource

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, success
from app.extensions import db
from app.models import DailyRecord, MedicalReport, ReportIndicator, User, VitalRecord
from app.models.monitoring import HealthReading
from app.services import demo_store
from app.services.health_rules import deviations, vital_signals
from app.services.forecast import LIMITS, _legacy_defaults
from app.services.report_indicators import LABELS

CONTEXTS = (
    "morning",
    "evening",
    "fasting",
    "postmeal",
    "premeal","post1h","post2h","bedtime","random",
    "before_exercise",
    "after_exercise",
    "lab",
    "other",
)
PRESSURE = ("systolic_pressure", "diastolic_pressure")
LIPIDS = {"TC": "tc", "TG": "tg", "LDL-C": "ldl", "HDL-C": "hdl"}
LIPID_ALIASES = {alias: code for code in LIPIDS for alias in LABELS[code]}
LIPID_ALIASES.update({"LDLC": "LDL-C", "HDLC": "HDL-C"})
METRICS = (*PRESSURE, "pulse", "glucose", *LIPIDS.values())
REPORT_FLAGS = {"high": "偏高", "low": "偏低", "abnormal": "异常"}


def _date(value):
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("日期格式应为 YYYY-MM-DD") from None
    if day.year < 1000 or day.isoformat() != value or value > demo_store.today_str():
        raise ValueError("日期无效或晚于北京时间今天")
    return day


def _number(field, raw):
    if raw is None:
        return None
    if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,3})?", str(raw)):
        raise ValueError(f"{field} 应为数字，最多保留三位小数")
    value = Decimal(str(raw))
    if field in PRESSURE or field == "pulse":
        low, high = LIMITS[field] if field in PRESSURE else (1, 999)
        if value != int(value) or not low <= value <= high:
            raise ValueError(f"{field} 应为 {low} 至 {high} 的整数")
        return int(value)
    low, high = (
        LIMITS["fasting_glucose"]
        if field == "glucose"
        else (Decimal("0.001"), Decimal("99.999"))
    )
    if not low <= value <= high:
        raise ValueError(f"{field} 录入范围为 {low} 至 {high} mmol/L")
    return value


def _payload():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body:
        raise ValueError("请求体必须是 JSON 对象")
    if body.keys() - {"date", "time", "context", "note", *METRICS}:
        raise ValueError("包含未知或只读字段")
    day = _date(body.get("date"))
    clock = body.get("time")
    if clock is not None and (
        not isinstance(clock, str)
        or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock)
    ):
        raise ValueError("测量时间应为 HH:mm")
    context = body.get("context")
    if context is None:
        context = "other"
    if context not in CONTEXTS:
        raise ValueError("测量场景无效")
    note = body.get("note")
    if note is not None and (not isinstance(note, str) or len(note) > 500):
        raise ValueError("备注应为 500 字以内的文本")
    fields = {field: _number(field, body.get(field)) for field in METRICS}
    if all(value is None for value in fields.values()):
        raise ValueError("请至少填写一项测量值")
    systolic, diastolic = fields["systolic_pressure"], fields["diastolic_pressure"]
    if systolic is not None and diastolic is not None and systolic <= diastolic:
        raise ValueError("收缩压须高于舒张压")
    return dict(
        reading_date=day, reading_time=clock, context=context, note=note, **fields
    )


def _entry(key, source, day, clock, context, note=None, **values):
    flags = []
    if (values.get(PRESSURE[0]) is None) != (values.get(PRESSURE[1]) is None):
        flags.append("血压仅记录一项")
    if values.get("glucose") is not None and context not in ("fasting", "postmeal","premeal","post1h","post2h","bedtime","random"):
        flags.append("血糖未区分空腹或餐后")
    if source != "report":
        signals=vital_signals(dict(values,fasting_glucose=values.get("glucose") if context=="fasting" else None))
        flags.extend(rule["title"] for rule in signals.values() if rule)
    return {
        "id": key,
        "source": source,
        "date": day.isoformat(),
        "time": clock,
        "context": context,
        "note": note,
        "flags": flags,
        **dict.fromkeys(METRICS),
        **values,
    }


def _manual(row):
    fields = {key: getattr(row, key) for key in METRICS}
    return _entry(
        row.id,
        "manual",
        row.reading_date,
        row.reading_time,
        row.context,
        row.note,
        **{k: float(v) if isinstance(v, Decimal) else v for k, v in fields.items()},
    )


def _daily(user_id, start, end):
    rows = (
        db.session.query(DailyRecord.record_date, VitalRecord)
        .join(VitalRecord, VitalRecord.daily_record_id == DailyRecord.id)
        .filter(
            DailyRecord.user_id == user_id,
            VitalRecord.user_id == user_id,
            DailyRecord.record_date.between(start, end),
        )
    )
    for day, row in rows:
        if row.measured_at and row.measured_at.date() != day:
            continue
        # Match the trend service's provenance checks, including partially edited legacy seeds.
        defaults = {}
        if row.demo_fields is None:
            defaults = _legacy_defaults(row, day, demo_store.store.vitals_by_record_id)
            if defaults and db.session.get(User, user_id).openid != "demo-openid":
                defaults = {}
        values = {}
        for key, (low, high) in LIMITS.items():
            value = getattr(row, key)
            if (
                value is None
                or key in (row.demo_fields or [])
                or not low <= value <= high
            ):
                continue
            value = int(value) if key in PRESSURE else float(value)
            if value != defaults.get(key):
                values[key] = value

        # One diary timestamp cannot establish the times of individual observations.
        clock = None
        # The old table has one timestamp for the whole row and no blood pressure context.
        for context, key in (
            ("postmeal", "postprandial_glucose"),
            ("fasting", "fasting_glucose"),
        ):
            if key in values:
                yield _entry(
                    f"daily-{row.id}-{context}",
                    "daily",
                    day,
                    clock,
                    context,
                    row.remark,
                    glucose=values.pop(key),
                )
        if values:
            yield _entry(
                f"daily-{row.id}-bp", "daily", day, clock, "other", row.remark, **values
            )


def _lipid_code(raw):
    label = normalize("NFKC", raw or "").strip().upper().replace("_", "-")
    annotated = re.fullmatch(r"([^()]+)\(([^()]+)\)", label)
    if annotated:
        name, short = (LIPID_ALIASES.get(part.strip()) for part in annotated.groups())
        return name if name == short else None
    return LIPID_ALIASES.get(label)


def _reports(user_id, start, end):
    rows = (
        db.session.query(MedicalReport.report_date, ReportIndicator)
        .join(ReportIndicator, ReportIndicator.report_id == MedicalReport.id)
        .filter(
            MedicalReport.user_id == user_id,
            ReportIndicator.user_id == user_id,
            MedicalReport.status == "completed",
            MedicalReport.report_date.between(start, end),
            db.or_(
                MedicalReport.file_url.is_(None),
                MedicalReport.file_url != "/storage/uploads/demo-report.pdf",
            ),
            MedicalReport.source.notin_(("demo", "sample")),
        )
        .order_by(MedicalReport.id.desc(), ReportIndicator.id.desc())
    )
    panels = {}
    for day, item in rows:
        # A stale code alone could misclassify e.g. non-HDL cholesterol as HDL-C.
        code = _lipid_code(item.indicator_name)
        if not code or (
            item.indicator_code and _lipid_code(item.indicator_code) != code
        ):
            continue
        unit = normalize("NFKC", item.unit or "").strip()
        value = item.value.strip()
        if not re.fullmatch(r"mmol\s*/\s*[Ll]", unit):
            continue
        if (
            not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", value)
            or Decimal(value) <= 0
        ):
            continue
        field = LIPIDS[code]
        panel = panels.get(item.report_id)
        if panel is None:
            panel = _entry(f"report-{item.report_id}", "report", day, None, "lab")
            panels[item.report_id] = panel
        elif panel[field] is not None:
            # Preserve repeated determinations without inventing a second complete panel.
            panel = _entry(
                f"report-{item.report_id}-{item.id}", "report", day, None, "lab"
            )
            panels[(item.report_id, item.id)] = panel
        panel[field] = float(value)
        if item.result_status in REPORT_FLAGS:
            panel["flags"].append(f"报告标记 {code} {REPORT_FLAGS[item.result_status]}")
    return panels.values()


def _stats(entries, key):
    samples = [row for row in entries if row[key] is not None]
    if not samples:
        return {
            "count": 0,
            "avg": None,
            "min": None,
            "max": None,
            "latest": None,
            "latest_date": None,
        }
    values = [row[key] for row in samples]
    mean = sum(Decimal(str(value)) for value in values) / len(values)
    return {
        "count": len(values),
        "avg": float(mean.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "min": min(values),
        "max": max(values),
        "latest": values[0],
        "latest_date": samples[0]["date"],
    }


class MonitoringResource(Resource):
    def get(self):
        try:
            end = _date(request.args.get("date", demo_store.today_str()))
        except ValueError as exc:
            return fail(str(exc))
        days = request.args.get("days", "30")
        if not re.fullmatch(r"[1-9][0-9]?", days) or int(days) > 90:
            return fail("days 应为 1 至 90 的整数")
        days = int(days)
        start = end - timedelta(days=days - 1)
        if start.year < 1000:
            return fail("查询起始日期无效")
        context = request.args.get("context")
        if context is not None and context not in CONTEXTS:
            return fail("测量场景无效")

        uid = current_user_id()
        query = HealthReading.query.filter(
            HealthReading.user_id == uid, HealthReading.reading_date.between(start, end)
        )
        if context:
            query = query.filter_by(context=context)
        entries = [_manual(row) for row in query.order_by(HealthReading.id.desc())]
        if context in (None, "other", "fasting", "postmeal"):
            entries.extend(
                row
                for row in _daily(uid, start, end)
                if not context or row["context"] == context
            )
        if context in (None, "lab"):
            entries.extend(_reports(uid, start, end))
        deviations(entries)
        entries.sort(key=lambda row: (row["date"], row["time"] or ""), reverse=True)
        return success(
            {
                "date": end.isoformat(),
                "days": days,
                "entries": entries,
                "stats": {key: _stats(entries, key) for key in METRICS},
            }
        )

    def post(self):
        try:
            fields = _payload()
        except ValueError as exc:
            return fail(str(exc))
        row = HealthReading(user_id=current_user_id(), **fields)
        db.session.add(row)
        db.session.commit()
        return success(_manual(row)), 201


def _owned_reading(reading_id):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", reading_id) or int(reading_id) > 2**63 - 1:
        return None
    return (
        HealthReading.query.filter_by(id=int(reading_id), user_id=current_user_id())
        .with_for_update()
        .one_or_none()
    )


class MonitoringDetailResource(Resource):
    def put(self, reading_id):
        row = _owned_reading(reading_id)
        if row is None:
            return fail("手动测量记录不存在", 40401, 404)
        try:
            fields = _payload()
        except ValueError as exc:
            return fail(str(exc))
        for key, value in fields.items():
            setattr(row, key, value)
        db.session.commit()
        return success(_manual(row))

    def delete(self, reading_id):
        row = _owned_reading(reading_id)
        if row is None:
            return fail("手动测量记录不存在", 40401, 404)
        db.session.delete(row)
        db.session.commit()
        return success()


def register(api):
    api.add_resource(MonitoringResource, "/monitoring")
    api.add_resource(MonitoringDetailResource, "/monitoring/<string:reading_id>")
