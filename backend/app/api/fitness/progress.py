"""Personal records and comparisons. Never mix equipment or loading conventions."""

import json
from collections import Counter, defaultdict
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from statistics import mean

from flask import request, send_file
from sqlalchemy.orm import defer

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, json_body, success
from app.extensions import db
from app.repositories.daily_repository import DailyRepository
from app.models import BodyDetail, HealthProfile, Workout
from app.services.report_files import FORMATS, _image, read_bytes

from .resources import Personal, day, goal_status, measurements, number, owned, today
from app.services.strength import strength
from .training import _serialize, _totals

GROUPS = json.loads(
    (Path(__file__).parents[2] / "data/muscles.json").read_text(encoding="utf8")
)
FIELDS = {
    "chest": 250,
    "hip": 250,
    "arm": 120,
    "thigh": 180,
    "activity": 2.5,
    "weekly": 21,
    "protein": 500,
}


def target_day():
    return day(request.args.get("date", today().isoformat()))


def training(uid, end, days, rep_target=10):
    latest = {}
    groups = Counter()
    records = defaultdict(list)
    last = None
    start = end - timedelta(days=days - 1)
    history = Workout.query.filter(
        Workout.user_id == uid, Workout.record_date <= end
    ).order_by(Workout.record_date, Workout.id)
    count = 0
    minutes = 0
    for row in history:
        last = row
        if row.record_date >= start:
            count += 1
            minutes += row.duration_min
        session = defaultdict(list)
        for ex in row.exercises:
            key = ex["name"], ex["mode"], ex.get("equipment", "")
            session[key].append(ex)
            if row.record_date >= start:
                groups[GROUPS.get(ex["name"], "自定义")] += len(ex["sets"])
        for key, items in session.items():
            latest[key] = items
            volume, sets = _totals(items)
            peak = max(s["weight_kg"] for ex in items for s in ex["sets"])
            records[key].append((row.record_date, float(volume), sets, peak))
    results = []
    for (name, mode, equipment), points in records.items():
        d, v, s, p = points[-1]
        if d < start:
            continue
        prev = points[-2][1] if len(points) > 1 else None
        results.append(
            dict(
                strength=strength(latest[name, mode, equipment], rep_target),
                name=name,
                mode=mode,
                equipment=equipment,
                date=d.isoformat(),
                sets=s,
                volume=v,
                previous=prev,
                change=round(100 * (v - prev) / prev, 2) if prev else None,
                max_weight=max(x[3] for x in points)
                if mode not in ("timed", "assisted")
                else None,
                best=max(x[1] for x in points),
                trend=[x[1] for x in points[-8:]],
            )
        )
    return dict(
        count=count,
        minutes=minutes,
        groups=[dict(name=k, sets=v) for k, v in groups.items()],
        records=sorted(results, key=lambda r: r["date"], reverse=True),
        last=_serialize(last) if last else None,
    )


def body(uid, end):
    profile = HealthProfile.query.filter_by(user_id=uid).first()
    history, w, h, last = measurements(uid, end - timedelta(days=27), end, profile)
    details = (
        BodyDetail.query.options(defer(BodyDetail.photo))
        .filter(BodyDetail.user_id == uid, BodyDetail.record_date <= end)
        .order_by(BodyDetail.record_date.desc())
        .limit(30)
        .all()
    )
    photos = {
        d
        for (d,) in db.session.query(BodyDetail.record_date).filter(
            BodyDetail.user_id == uid,
            BodyDetail.photo.isnot(None),
            BodyDetail.record_date.in_([r.record_date for r in details]),
        )
    }
    settings = {}
    for (metrics,) in (
        db.session.query(BodyDetail.metrics)
        .filter(BodyDetail.user_id == uid, BodyDetail.record_date <= end)
        .order_by(BodyDetail.record_date.desc())
    ):
        if len(settings) == 3:
            break
        for k in ("activity", "weekly", "protein"):
            if k in metrics:
                settings.setdefault(k, metrics[k])
    info = dict(
        settings=settings,
        details=[
            dict(
                date=r.record_date.isoformat(),
                metrics=r.metrics,
                photo=r.record_date in photos,
            )
            for r in details
        ],
        weight=w,
        height=h,
        bmi=round(w / (h / 100) ** 2, 1) if h and w else None,
    )
    sex = {"男": 5, "male": 5, "女": -161, "female": -161}.get(
        profile.gender if profile else None
    )
    if (
        end == today()
        and h
        and w
        and sex is not None
        and profile.age
        and 19 <= profile.age <= 78
    ):
        ree = 10 * w + 6.25 * h - 5 * profile.age + sex
        if ree > 0:
            info["rest"] = round(ree)
            if settings.get("activity"):
                info["tdee"] = round(ree * settings["activity"])
    weeks = [
        [
            r["weight_kg"]
            for r in history
            if end - timedelta(days=i + 6) <= day(r["date"]) <= end - timedelta(days=i)
        ]
        for i in (0, 7)
    ]
    if min(map(len, weeks)) >= 3:
        recent, previous = map(mean, weeks)
        delta = recent - previous
        info.update(weekly_change=round(delta, 2), stable=abs(delta) < 0.2)
        goal = goal_status(uid, end, w, last)
        if (
            goal
            and abs(delta) >= 0.2
            and 0 < (weeks_left := (goal["target_kg"] - recent) / delta) <= 52
        ):
            info["eta"] = (end + timedelta(days=round(7 * weeks_left))).isoformat()
    return info


class ProgressResource(Personal):
    def get(self):
        uid = current_user_id()
        end = target_day()
        raw = request.args.get("days", "7")
        if raw not in ("7", "30", "90"):
            return fail("请选择 7、30 或 90 天")
        days = int(raw)
        target = request.args.get("target_reps","10")
        if target not in {str(i) for i in range(1,31)}:
            return fail("目标次数应为 1 至 30 的整数")
        return success(
            dict(
                date=end.isoformat(),
                days=days,
                training=training(uid, end, days, int(target)),
                body=body(uid, end),
            )
        )

    def put(self):
        uid = current_user_id()
        d = target_day()
        payload = json_body()
        if not isinstance(payload, dict) or payload.keys() - FIELDS.keys():
            return fail("请检查字段")
        fields = {
            k: float(number(payload, k, 1, FIELDS[k]))
            for k in payload
            if payload[k] not in ("", None)
        }
        if fields.get("weekly", 1) % 1:
            return fail("周训练次数必须是整数")
        DailyRepository.lock_user(uid)
        row = owned(BodyDetail, uid, d)
        if not row and not fields:
            return fail("请填写至少一项")
        if not row:
            row = BodyDetail(user_id=uid, record_date=d)
            db.session.add(row)
        row.metrics = fields
        if not fields and not row.photo:
            db.session.delete(row)
        db.session.commit()
        return success(fields)


class PhotoResource(Personal):
    def post(self):
        uid = current_user_id()
        d = target_day()
        f = request.files.get("file")
        suffix = Path(f.filename).suffix.lower() if f else ""
        if suffix not in FORMATS or suffix == ".pdf":
            return fail("请上传照片")
        with _image(read_bytes(f.stream), suffix) as image:
            image.thumbnail((1280, 1280))
            stream = BytesIO()
            image.save(stream, format="JPEG", quality=84, exif=b"")
        DailyRepository.lock_user(uid)
        row = owned(BodyDetail, uid, d)
        if not row:
            row = BodyDetail(user_id=uid, record_date=d, metrics={})
            db.session.add(row)
        row.photo = stream.getvalue()
        db.session.commit()
        return success(True)

    def get(self):
        row = BodyDetail.query.filter_by(
            user_id=current_user_id(), record_date=target_day()
        ).first()
        if not row or not row.photo:
            return fail("未找到照片", 40401, 404)
        result = send_file(
            BytesIO(row.photo), mimetype="image/jpeg", etag=False, conditional=False
        )
        result.headers["Cache-Control"] = "private, no-store"
        return result

    def delete(self):
        DailyRepository.lock_user(current_user_id())
        row = owned(BodyDetail, current_user_id(), target_day())
        if not row or not row.photo:
            return fail("未找到照片", 40401, 404)
        row.photo = None
        if not row.metrics:
            db.session.delete(row)
        db.session.commit()
        return success(True)
