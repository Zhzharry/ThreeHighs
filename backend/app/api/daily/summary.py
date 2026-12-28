"""Read a date without implicitly creating a diary."""

from datetime import datetime

from flask import request

from app.api.common.identity import current_user_id
from app.api.common.responses import success
from app.api.fitness.resources import Personal, day, meal_rows, nutrition, today
from app.models import (
    BodyDetail,
    BodyMeasurement,
    EnergyLog,
    HealthReading,
    MedicalReport,
    UserSettings,
    Workout,
)
from app.repositories.daily_repository import DailyRepository
from app.services.demo_store import CN_TZ, store


def snapshot(uid, d):
    alerts = store.list_alerts(d.isoformat(), uid)
    events = []

    def add(clock, title, detail="", report_id=None):
        events.append(
            dict(time=clock or "", title=title, detail=detail, report_id=report_id)
        )

    rows = meal_rows(uid, d)
    for row in rows:
        add(
            row.created_at.strftime("%H:%M") if row.created_at.date() == d else None,
            row.meal_name,
            "、".join(f["name"] for f in DailyRepository._foods(row) if f.get("name")),
        )
    for r in HealthReading.query.filter_by(user_id=uid, reading_date=d):
        fields = (
            (
                "血压",
                f"{r.systolic_pressure}/{r.diastolic_pressure}"
                if r.systolic_pressure
                else None,
            ),
            ("血糖", r.glucose),
            ("心率", r.pulse),
            ("TC", r.tc),
            ("TG", r.tg),
            ("LDL", r.ldl),
            ("HDL", r.hdl),
        )
        add(
            r.reading_time,
            "测量",
            " · ".join(k + " " + str(v) for k, v in fields if v is not None),
        )
    for r in MedicalReport.query.filter_by(user_id=uid, report_date=d):
        add(None, "体检报告", r.file_name, r.id)
    body = BodyMeasurement.query.filter_by(user_id=uid, record_date=d).first()
    if body:
        add(None, "体测", f"{body.weight_kg} kg")
    if (
        BodyDetail.query.with_entities(BodyDetail.id)
        .filter_by(user_id=uid, record_date=d)
        .first()
    ):
        add(None, "围度记录", "在成长分析查看")
    active = 0
    for w in Workout.query.filter_by(user_id=uid, record_date=d):
        add(None, w.name, f"{w.duration_min} 分钟 · {w.sets_count} 组")
        active += float(w.active_kcal)
    energy = EnergyLog.query.filter_by(user_id=uid, record_date=d).first()
    base = float(energy.baseline_kcal) if energy and energy.baseline_kcal else None
    intake = nutrition(rows)["intake_kcal"] if rows else None
    balance = (
        round(base + active - intake, 1)
        if base and intake is not None and energy.complete
        else None
    )
    settings = UserSettings.query.filter_by(user_id=uid).first()
    due = bool(
        d == today()
        and settings
        and settings.daily_record_reminder_enabled
        and (settings.daily_record_reminder_time or "20:30")
        <= datetime.now(CN_TZ).strftime("%H:%M")
    )
    return dict(
        date=d.isoformat(),
        events=sorted(events, key=lambda x: x["time"] or "99"),
        notify=bool(
            settings
            and settings.alert_push_enabled
            and any(not a["is_read"] for a in alerts)
        ),
        alerts=alerts,
        intake=intake,
        active=round(active, 1),
        baseline=base,
        balance=balance,
        due=due,
    )


class SummaryResource(Personal):
    def get(self):
        return success(snapshot(current_user_id(), day(request.args.get("date"))))
