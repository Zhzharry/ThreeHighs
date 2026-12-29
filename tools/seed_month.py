"""Create a fresh, isolated month of fictional records for the localhost preview."""

import json
import random
import secrets
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from statistics import mean
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import create_app
from app.config import Config
from app.repositories import daily_repository, task_alert_repository
from app.services import demo_store
from app.services.nutrition import catalogue

DEST = ROOT / "backend/storage/month-preview"
NOW = datetime.now(demo_store.CN_TZ)
TODAY = NOW.date()
START = TODAY - timedelta(days=31)
# Cooked weights and mixed-dish IDs refer to the same catalogue as the meal editor.
BREAKFAST = [
    ("牛奶燕麦配鸡蛋", "2708383:235 173424:50 171688:120 170187:10"),
    ("全谷吐司配酸奶", "168013:85 170886:180 173424:50 168409:80"),
    ("小米饭和鸡蛋羹", "168871:155 dish-eggsteam:140 169999:100 170886:130"),
    ("烤红薯和水煮蛋", "168483:180 173424:55 170886:180 170158:16"),
    ("番茄鸡蛋面", "dish-eggnoodles:380 173424:50 169097:130 170187:10"),
    ("玉米鸡蛋配酸奶", "169999:180 173424:55 170886:160 173944:95"),
    ("白粥和全谷面包", "dish-riceporridge:260 168013:75 173424:55 170187:15"),
]
MAINS = [
    ("青椒牛肉盖饭", "169757:215 dish-beef:165 dish-cabbage:160"),
    ("西兰花炒鸡配糙米饭", "169704:190 171075:115 dish-broccoli:160 dish-cucumber:95"),
    ("番茄炒蛋家常豆腐", "169757:175 dish-tomatoegg:180 dish-tofu:130"),
    ("里脊肉配时蔬", "169704:210 168250:125 dish-greens:155 dish-potatopepper:100"),
    ("虾仁炒饭配生菜", "2708956:260 dish-lettuce:150 169097:105"),
    ("鸡蛋面配牛肉菠菜", "168926:205 dish-beef:125 dish-spinach:150"),
    ("家常豆腐和丝瓜炒蛋", "169757:185 dish-tofu:165 dish-loofahegg:155"),
    ("蛋炒饭配蒜蓉西兰花", "dish-eggrice:255 dish-broccoli:155 dish-eggsteam:125"),
    ("小米饭配鸡肉土豆丝", "168871:170 171075:110 dish-potato:120 dish-cabbage:150"),
    ("糙米饭配里脊和炒蛋", "169704:195 168250:110 dish-greenegg:155 dish-lettuce:95"),
    ("虾仁杂蔬配米饭", "169757:200 168080:205 dish-zucchiniegg:160"),
    ("时蔬牛肉配烤红薯", "168483:200 dish-beef:175 dish-greens:155 169999:105"),
    ("家常豆腐配炒青菜", "169704:190 dish-tofu:180 dish-spinach:145 173424:50"),
    ("鸡肉西兰花配番茄炒蛋", "dish-ricechicken:355 dish-tomatoegg:165 168409:110"),
]
EXTRA = [
    ("苹果和坚果", "171688:155 170158:15"),
    ("香蕉酸奶", "173944:95 170886:120"),
    ("梨和核桃", "169118:160 170187:13"),
    ("橙子和酸奶", "169097:185 170886:130"),
    ("玉米和腰果", "169999:105 170571:12"),
]


def strength(i):
    def exercise(name, weight, reps, n, side=False):
        return {
            "name": name,
            "mode": "per_side" if side else "total",
            "equipment": "双侧独立器械" if side else "固定器械",
            "sets": [
                {
                    "weight_kg": weight,
                    "reps": reps,
                    "rpe": 7 + int(j >= 2),
                    "rest_seconds": 90,
                }
                for j in range(n)
            ],
        }

    return [
        exercise("高位下拉", [30, 32.5, 35, 37.5, 40][i // 7], 8, 4, True),
        exercise("坐姿划船", 25 + 2.5 * (i // 10), 10, 3),
        exercise("坐姿推胸", 20 + 2.5 * (i // 12), 10, 3),
    ]


def report(call, day, index):
    import fitz

    rows = [
        ("空腹血糖", "7.32", "6.86", "3.9-6.1"),
        ("总胆固醇", "6.20", "5.78", "3.0-5.2"),
        ("甘油三酯", "2.38", "1.91", "0.5-1.7"),
        ("低密度脂蛋白胆固醇", "3.82", "3.51", "0.0-3.4"),
        ("高密度脂蛋白胆固醇", "1.14", "1.20", "1.0-2.0"),
    ]
    with fitz.open() as doc:
        p = doc.new_page(width=640, height=495)
        p.insert_text(
            (32, 45), "模拟体检报告 · 仅供软件演示", fontname="china-s", fontsize=22
        )
        p.insert_text((32, 78), day, fontsize=15)
        for n, (name, a, b, ref) in enumerate(rows):
            p.insert_text((32, 135 + 60 * n), name, fontname="china-s", fontsize=16)
            p.insert_text(
                (250, 135 + 60 * n),
                f"{b if index else a}    mmol/L          {ref}",
                fontsize=16,
            )
            p.draw_line((32, 150 + 60 * n), (602, 150 + 60 * n), color=(0.7, 0.8, 0.8))
        p.insert_text(
            (32, 455),
            "合成数据，非医疗文书，不用于诊疗。",
            fontname="china-s",
            fontsize=14,
        )
        pdf = doc.tobytes(deflate=True)
    upload = call(
        "POST",
        "/reports/upload",
        form={
            "file": (BytesIO(pdf), f"demo-{day}.pdf"),
            "report_date": day,
            "source": "pdf",
        },
    )
    path = "/reports/" + str(upload["report_id"])
    call("POST", path + "/recognize")
    found = call("GET", path + "/indicators")
    if sorted(float(item["value"]) for item in found) != sorted(
        float(r[1 + index]) for r in rows
    ):
        raise ValueError(found)
    call("PATCH", path, {"action": "confirm", "review_note": "合成演示，已核对原文"})


def populate(folder):
    class Month(Config):
        APP_ENV = "testing"
        TESTING = True
        SECRET_KEY = secrets.token_hex(32)
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + (folder / "preview.sqlite").as_posix()
        SQLALCHEMY_ENGINE_OPTIONS = {}  # noqa: RUF012
        UPLOAD_FOLDER = str(folder / "uploads")
        AUTH_REQUIRED = HEALTH_CONSENT_REQUIRED = TOKEN_VERSION_REQUIRED = True
        AUTO_CREATE_TABLES = DOMAIN_REPOSITORIES_ENABLED = True
        WECHAT_LOGIN_MODE = "mock"
        WECHAT_MOCK_OPENID = "synthetic-month"
        SEED_DEMO = PERSIST_DEMO_STATE = RATELIMIT_ENABLED = False
        DEEPSEEK_API_KEY = ""
        RATELIMIT_STORAGE_URI = "memory://"

    application = create_app(Month)
    c = application.test_client()

    def call(method, path, body=None, form=None):
        r = c.open("/api/v1" + path, method=method, json=body, data=form)
        if not r.is_json or r.status_code >= 300 or r.json["code"] != 0:
            raise RuntimeError(
                (
                    method,
                    path,
                    r.status_code,
                    r.json.get("message") if r.is_json else "non JSON",
                )
            )
        return r.json["data"]

    rng = random.Random(3021)
    token = call("POST", "/auth/wechat-login", {"code": "offline-month"})["token"]
    c.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + token
    call(
        "PUT",
        "/me/consents",
        {
            "privacy_policy_accepted": True,
            "user_agreement_accepted": True,
            "health_data_consent": True,
        },
    )
    call("PUT", "/me/profile", {"nickname": "林先生 · 模拟月报", "age": 56})
    call(
        "PUT",
        "/me/settings",
        {
            "alert_push_enabled": True,
            "daily_record_reminder_enabled": True,
            "daily_record_reminder_time": "20:30",
        },
    )
    call(
        "PUT",
        "/fitness/goal",
        {
            "start_kg": 78.6,
            "target_kg": 75,
            "target_date": (TODAY + timedelta(days=60)).isoformat(),
        },
    )
    call(
        "PUT",
        "/fitness/plans",
        {
            "items": [
                {"weekday": n, "name": "全身器械训练", "exercises": strength(31)}
                for n in sorted(
                    (START + timedelta(days=j)).isoweekday() for j in (1, 4)
                )
            ]
        },
    )
    foods = catalogue().items
    calories = []
    previous = 0
    # Freeze only the simulated clock for this temporary, single-process fixture.
    # The normal application still rejects edits to historical tasks.
    for i in range(32):
        d = START + timedelta(days=i)
        stamp = d.isoformat()
        full = d < TODAY
        minute = 1440 if full else NOW.hour * 60 + NOW.minute
        weekend = d.weekday() >= 5
        gym = i % 7 in (1, 4)
        moving = gym or i % 7 not in (0, 5)
        evening = minute >= 21 * 60
        sugar_done = minute >= 570
        w = round(78.6 - 0.035 * i + (rng.uniform(-0.36, 0.36) if i else 0), 1)
        sysbp = round(142 - 0.29 * i + 5 * previous + rng.gauss(0, 4.4))
        dia = round(89 - 0.13 * i + 2 * previous + rng.gauss(0, 2.4))
        fg = round(7.15 - 0.017 * i + 0.32 * previous + rng.uniform(-0.36, 0.35), 2)
        pg = round(fg + 2.4 + rng.uniform(-0.55, 0.82), 2)

        def at(h, m=0, d=d, minute=minute):
            return datetime.combine(d, datetime.min.time()) + timedelta(
                minutes=min(h * 60 + m, minute)
            )

        def clock():
            return current  # noqa: B023 - immediately scoped to the simulated day

        current = at(6, 50)
        with (
            patch.object(demo_store, "today_str", return_value=stamp),
            patch("app.api.daily.resources.today_str", return_value=stamp),
            patch.object(task_alert_repository, "_now", clock),
            patch.object(daily_repository, "_now", clock),
        ):
            if i in (0, 15):
                names = ["晨间血压和体重", "空腹血糖", "记录三餐", "晚间复测"]
                if i >= 15:
                    names.insert(2, "早餐后测血糖")
                call(
                    "PUT",
                    "/daily-task-templates/current",
                    {
                        "effective_date": stamp,
                        "items": [{"task_name": n} for n in names],
                    },
                )
            data = call("GET", "/daily-records/today")
            base = "/daily-records/" + str(data["record"]["id"])
            current = at(7, 5)
            vitals = {
                "systolic_pressure": sysbp,
                "diastolic_pressure": dia,
                "fasting_glucose": fg,
                "weight_kg": w,
                "measured_at": current.isoformat(),
                "remark": "模拟记录 · 晨起测量",
            }
            if sugar_done:
                vitals.update(
                    postprandial_glucose=pg, remark="模拟记录 · 晨起及早餐后汇总"
                )
            call("PATCH", base + "/vitals", vitals)
            call(
                "PUT",
                "/fitness/measurements",
                {
                    "date": stamp,
                    "height_cm": 172,
                    "weight_kg": w,
                    "waist_cm": round(94 - 0.045 * i + rng.uniform(-0.3, 0.3), 1),
                    "body_fat_pct": round(26.4 - 0.033 * i + rng.uniform(-0.3, 0.3), 1),
                },
            )
            if i % 7 == 0 or not full:
                call(
                    "PUT",
                    "/fitness/progress?date=" + stamp,
                    {
                        "hip": 99 - i * 0.03,
                        "arm": 31 + i * 0.01,
                        "chest": 100 - i * 0.02,
                        "thigh": 55 - i * 0.01,
                        "activity": 1.4,
                        "weekly": 5,
                        "protein": 85,
                    },
                )
            if evening and i not in (6, 16, 23):
                call(
                    "POST",
                    "/monitoring",
                    {
                        "date": stamp,
                        "time": "20:45",
                        "context": "evening",
                        "systolic_pressure": sysbp + rng.randint(-8, 4),
                        "diastolic_pressure": dia + rng.randint(-5, 3),
                        "pulse": rng.randint(65, 84),
                        "note": "模拟 · 晚间复测",
                    },
                )
            call(
                "POST",
                "/monitoring",
                {
                    "date": stamp,
                    "time": at(7, 6).strftime("%H:%M"),
                    "context": "morning",
                    "pulse": rng.randint(61, 78),
                    "note": "模拟 · 晨间脉搏",
                },
            )
            breakfast = BREAKFAST[(i + i // 7) % 7]
            lunch = MAINS[(i * 3 + i // 6) % len(MAINS)]
            dinner = MAINS[(i * 5 + 5) % len(MAINS)]
            if dinner == lunch:
                dinner = MAINS[(i * 5 + 6) % len(MAINS)]
            meals = [
                (450, "breakfast", breakfast),
                (745, "lunch", lunch),
                (1120, "dinner", dinner),
            ]
            if i % 6 != 2:
                meals.insert(2, (940, "extra", EXTRA[i % len(EXTRA)]))
            for t, kind, (name, menu) in meals:
                if t > minute:
                    continue
                current = at(*divmod(t, 60))
                parts = []
                factor = rng.uniform(0.91, 1.15) + (
                    0.21 if weekend and kind == "dinner" else 0
                )
                for part in menu.split():
                    key, g = part.split(":")
                    grams = round(int(g) * factor) if key != "173424" else 50
                    parts.append(
                        {
                            "name": foods[key]["name"],
                            "food_id": key,
                            "amount": f"{grams}克",
                        }
                    )
                saved = call(
                    "POST",
                    base + "/meals",
                    {"meal_type": kind, "meal_name": name, "foods": parts},
                )
                if i == 0 and kind != "extra":
                    call(
                        "POST",
                        "/nutrition/templates",
                        {"name": name, "meal_id": saved["id"]},
                    )
            intake = call("GET", base + "/meals")["summary"]
            if intake["missing"]:
                raise ValueError((stamp, intake["missing"]))
            if full:
                calories.append(intake["calories"])
            call(
                "PUT",
                "/fitness/energy",
                {"date": stamp, "baseline_kcal": 2010, "complete": minute >= 1260},
            )
            if moving and minute >= 1215:
                sport = "general" if gym else ("cycle" if i % 7 == 3 else "walk")
                duration = rng.randint(38, 50) if gym else rng.randint(24, 42)
                call(
                    "POST",
                    "/fitness/workouts",
                    {
                        "date": stamp,
                        "name": {
                            "cycle": "公园骑行",
                            "walk": "晚饭后散步",
                            "general": "器械力量训练",
                        }[sport],
                        "weight_kg": w,
                        "duration_min": duration,
                        "intensity": sport,
                        "heart_rate": rng.randint(96, 119),
                        "exercises": strength(i) if gym else [],
                        "note": "模拟训练",
                    },
                )
                if gym:
                    for context, time, val in [
                        ("before_exercise", "19:15", pg),
                        ("after_exercise", "20:10", pg - rng.uniform(0.15, 0.9)),
                    ]:
                        call(
                            "POST",
                            "/monitoring",
                            {
                                "date": stamp,
                                "time": time,
                                "context": context,
                                "glucose": round(val, 2),
                                "note": "模拟 · 训练日",
                            },
                        )
            note = (
                "周末和家人一起吃饭"
                if weekend
                else ("下班后去健身房" if gym else "工作日家常便饭")
            )
            if not full:
                note = "今天继续记录，未到的餐次留空"
            current = at(21, 15)
            call(
                "PATCH",
                base,
                {
                    "note": "模拟月报 · " + note,
                    "mood": rng.choice(["平稳", "愉快", "平稳", "平稳", "疲惫"]),
                },
            )
            for task in data["tasks"]:
                minutes = {
                    "晨间血压和体重": 427,
                    "空腹血糖": 428,
                    "早餐后测血糖": 570,
                    "记录三餐": 1125,
                    "晚间复测": 1260,
                }[task["task_name"]]
                if minutes <= minute and not (minutes == 1260 and i in (6, 16, 23)):
                    current = at(*divmod(minutes, 60))
                    call("PATCH", f"/daily-tasks/{task['id']}", {"is_done": True})
        previous = 1 if intake["calories"] > 2060 else 0
        if i in (2, 28):
            report(call, stamp, int(i == 28))
        if i % 7 == 3 and minute >= 510:
            call(
                "POST",
                "/monitoring",
                {
                    "date": stamp,
                    "time": "08:30",
                    "context": "lab",
                    "tc": round(6.05 - i * 0.012, 2),
                    "tg": round(2.25 - i * 0.01, 2),
                    "ldl": round(3.87 - i * 0.01, 2),
                    "hdl": 1.19,
                    "note": "模拟 · 血脂追踪",
                },
            )
        if i % 8 == 7:
            print("模拟数据已写入", i + 1, "天", flush=True)
    call(
        "PUT",
        "/me/health-profile",
        {
            "age": 56,
            "gender": "男",
            "height_cm": 172,
            "weight_kg": w,
            "chronic_types": ["hypertension", "diabetes", "hyperlipidemia"],
            "medical_history": "虚构案例 · 血压、血糖及血脂随访",
            "medication": "模拟档案，未填写用药方案",
        },
    )
    # Demo seeding must never transmit records or fabricate assistant messages.
    counts = call("GET", "/trends/vitals?range=90d")["sample_counts"]
    status = {
        f: call("GET", "/predictions/compare?field=" + f)["status"] for f in counts
    }
    review = call("GET", "/monitoring/review?days=30")
    if (
        not review["reports"]
        or review["meal_days"] != 30
        or not all(status[k] == "ok" for k, v in counts.items() if v == 32)
    ):
        raise RuntimeError("演示数据复核失败")
    with application.app_context():
        from app.extensions import db

        db.session.remove()
        db.engine.dispose()
    # The preview stores absolute report paths. Point them at the final directory
    # before publishing, and close every SQLite handle before the Windows rename.
    with closing(sqlite3.connect(folder / "preview.sqlite")) as con, con:
        for ident, source in con.execute(
            "select id,file_url from medical_reports"
        ).fetchall():
            pdf = Path(source)
            if pdf.parent != folder / "uploads" or not pdf.is_file():
                raise ValueError("报告原件不在演示目录")
            con.execute(
                "update medical_reports set file_url=?, uploaded_at=report_date||' 10:30:00', reviewed_at=report_date||' 10:45:00' where id=?",
                (str(DEST / "uploads" / pdf.name), ident),
            )
        con.execute(
            "update health_readings set created_at=reading_date||' '||reading_time||':00', updated_at=reading_date||' '||reading_time||':00'"
        )
        con.execute(
            "update workouts set created_at=record_date||' 20:10:00', updated_at=record_date||' 20:10:00'"
        )
        con.execute("update weight_goals set record_date=?", (str(START),))
        con.execute("update workout_plans set effective_date=?", (str(START),))
        con.execute(
            "update health_alerts set is_read=1 where record_date < ?",
            (str(TODAY - timedelta(days=2)),),
        )
        if con.execute("pragma foreign_key_check").fetchall():
            raise RuntimeError("foreign keys")
        tables = [
            "daily_records",
            "daily_tasks",
            "meal_records",
            "health_readings",
            "body_measurements",
            "workouts",
            "health_alerts",
            "medical_reports",
            "report_indicators",
            "ai_messages",
            "energy_logs",
        ]
        summary = {
            table: con.execute(f"select count(*) from {table}").fetchone()[0]
            for table in tables
        }
        summary["food_rows"] = con.execute(
            "select sum(json_array_length(food_text)) from meal_records"
        ).fetchone()[0]
    return {
        "start": str(START),
        "end": str(TODAY),
        "counts": summary,
        "forecast": status,
        "mean_kcal": round(mean(calories)),
        "days_with_meals": review["meal_days"],
    }


if __name__ == "__main__":
    if DEST.exists():
        raise SystemExit("已有独立演示库，保留现有数据，不重复写入。")
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=DEST.parent, prefix="month-build-", ignore_cleanup_errors=True
    ) as tmp:
        stage = Path(tmp) / "month"
        stage.mkdir()
        result = populate(stage)
        summary = json.dumps(result, ensure_ascii=False, indent=2)
        (stage / "ready.json").write_text(summary, "utf8")
        stage.rename(DEST)
        print(summary)
