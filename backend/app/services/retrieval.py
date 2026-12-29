"""Read-only local retrieval. Only the public nutrition catalogue is cached."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from app.extensions import db
from app.models import (
    Announcement,
    BodyMeasurement,
    DailyRecord,
    HealthReading,
    MealRecord,
    MedicalReport,
    ReportIndicator,
    User,
    VitalRecord,
    Workout,
)
from app.repositories.daily_repository import MEAL_NAMES, DailyRepository
from app.services import demo_store, nutrition
from app.services.forecast import LIMITS, _legacy_defaults
from app.services.portion import parse_amount
from app.services.rag_demo import _shorten, _text

NUTRIENTS = {
    "calories": "热量",
    "carbs_g": "碳水",
    "protein_g": "蛋白质",
    "fiber_g": "膳食纤维",
    "fat": "脂肪",
    "sugar": "总糖",
    "salt": "盐",
}
METRICS = {
    "systolic_pressure": ("收缩压", "mmHg"),
    "diastolic_pressure": ("舒张压", "mmHg"),
    "pulse": ("脉搏", "次/分"),
    "glucose": ("血糖", "mmol/L"),
    "fasting_glucose": ("空腹血糖", "mmol/L"),
    "postprandial_glucose": ("餐后血糖", "mmol/L"),
    "tc": ("总胆固醇", "mmol/L"),
    "tg": ("甘油三酯", "mmol/L"),
    "ldl": ("低密度脂蛋白胆固醇", "mmol/L"),
    "hdl": ("高密度脂蛋白胆固醇", "mmol/L"),
    "weight_kg": ("体重", "kg"),
    "waist_cm": ("腰围", "cm"),
    "body_fat_pct": ("体脂率", "%"),
    "height_cm": ("身高", "cm"),
}
SCENES = {
    "morning": "早晨",
    "evening": "晚间",
    "fasting": "空腹",
    "postmeal": "餐后",
    "before_exercise": "运动前",
    "after_exercise": "运动后",
    "lab": "化验",
}
SPORTS = {"walk": "步行", "run": "跑步", "cycle": "骑行", "swim": "游泳"}
ALIASES = {
    "血压": "血压 bp",
    "收缩压": "收缩压 高压 sbp",
    "舒张压": "舒张压 低压 dbp",
    "脉搏": "心率 脉搏 心跳",
    "血糖": "血糖 葡萄糖 glu glucose",
    "空腹血糖": "空腹血糖 空腹葡萄糖 空腹 fpg fbg",
    "餐后血糖": "饭后血糖 餐后血糖 餐后2小时血糖 餐后两小时血糖 ppg 2hpg",
    "糖化": "糖化血红蛋白 糖化 hba1c a1c",
    "血脂": "血脂",
    "总胆固醇": "总胆固醇 tc chol",
    "甘油三酯": "甘油三酯 甘油三脂 tg",
    "低密度": "低密度脂蛋白胆固醇 低密度脂蛋白 低密度 坏胆固醇 ldl-c ldl ldlc",
    "高密度": "高密度脂蛋白胆固醇 高密度脂蛋白 高密度 好胆固醇 hdl-c hdl hdlc",
    "尿酸": "尿酸 ua",
    "体重": "体重 体重大概 体重秤",
    "体脂": "体脂率 体脂",
    "身高": "身高",
    "腰围": "腰围",
    "体测": "体测 身体测量",
    "报告": "报告 体检 化验单 检验单 化验结果",
    "异常": "异常 超标 偏高 偏低 不正常",
    "测量": "测量 监测 测了 读数",
    "饮食": "餐食 饮食 吃了 吃的 吃过 吃什么 吃多少 摄入 三餐 膳食",
    "早餐": "早餐 早饭",
    "午餐": "午餐 午饭 中饭 中餐",
    "晚餐": "晚餐 晚饭",
    "加餐": "加餐 夜宵 宵夜",
    "热量": "热量 能量 千卡 大卡 卡路里 kcal",
    "碳水": "碳水化合物 碳水",
    "蛋白质": "蛋白质 蛋白",
    "膳食纤维": "膳食纤维 纤维",
    "脂肪": "脂肪 油脂",
    "盐": "食盐 盐分 盐",
    "总糖": "总糖 糖分 含糖 糖量",
    "运动": "运动 训练 锻炼 健身 消耗 活动热量 跑了 练了",
    "步行": "步行 散步 走路 快走",
    "跑步": "跑步 慢跑 晨跑 夜跑",
    "游泳": "游泳",
    "骑行": "骑行 骑车 自行车",
    "公告": "公告 通知",
}
WORDS = {word: topic for topic, words in ALIASES.items() for word in words.split()}
PATTERN = re.compile(
    "|".join(
        rf"(?<![a-z]){word}(?![a-z])" if word.isascii() else word
        for word in sorted(WORDS, key=len, reverse=True)
    )
)
GROUPS = {
    "血压": {"收缩压", "舒张压"},
    "血糖": {"空腹血糖", "餐后血糖"},
    "血脂": {"低密度", "高密度", "总胆固醇", "甘油三酯"},
    "运动": set(SPORTS.values()),
    "饮食": set(MEAL_NAMES.values()),
}
CLINICAL = {
    "血压",
    "血糖",
    "血脂",
    "糖化",
    "尿酸",
    "脉搏",
    "体重",
    "身高",
    "腰围",
    "体脂",
}
for group in ("血压", "血糖", "血脂"):
    CLINICAL.update(GROUPS[group])


def _topics(text):
    return {WORDS[m.group()] for m in PATTERN.finditer(nutrition.key(text))}


def _terms(text):
    """Character bigrams preserve names outside the lexicon. Concepts share a vector axis."""
    text = nutrition.key(text)
    counts = Counter(re.findall(r"[a-z0-9]+|(?=([\u3400-\u9fff]{2}))", text))
    counts.pop("", None)
    counts.update(re.findall("[a-z0-9]+", text))
    topics = _topics(text)
    topics.update(group for group, children in GROUPS.items() if children & topics)
    for topic in topics:
        counts["@" + topic] = 3
    return counts


@dataclass
class Evidence:
    source: str
    source_id: str
    content: str
    keywords: str
    day: date | None = None
    facts: list | dict | None = None


def _rank(query, docs):
    """Okapi BM25 (k1=1.2, b=.75) plus cosine of sparse term-frequency vectors."""
    if not docs:
        return []
    q = _terms(query)
    vectors = [_terms(doc.keywords) for doc in docs]
    df = Counter(term for v in vectors for term in v)
    avg = max(1, sum(v.total() for v in vectors) / len(docs))
    norm = math.hypot(*q.values()) or 1
    scored = []
    for doc, v in zip(docs, vectors):
        common = q.keys() & v.keys()
        if not common:
            continue
        k = 1.2 * (0.25 + 0.75 * v.total() / avg)
        lexical = math.fsum(
            math.log1p((len(docs) - df[t] + 0.5) / (df[t] + 0.5))
            * v[t]
            * 2.2
            / (v[t] + k)
            for t in common
        )
        cosine = sum(v[t] * q[t] for t in common) / (norm * math.hypot(*v.values()))
        score = lexical + 4 * cosine
        scored.append((score, doc))
    # SQL reads are newest first, including time and primary key tie breakers.
    scored.sort(key=lambda pair: (pair[0], pair[1].day or date.min), reverse=True)
    return [doc for _, doc in scored]


def _rows(model, uid, day):
    """Scope both sides of every ownership join before reading any record."""
    if model in (MealRecord, VitalRecord):
        stamp = DailyRecord.record_date
        query = (
            db.session.query(model, stamp)
            .join(DailyRecord, model.daily_record_id == DailyRecord.id)
            .filter(DailyRecord.user_id == uid)
        )
    elif model is ReportIndicator:
        stamp = MedicalReport.report_date
        query = (
            db.session.query(model, stamp)
            .join(MedicalReport, model.report_id == MedicalReport.id)
            .filter(
                MedicalReport.user_id == uid,
                MedicalReport.status == "completed",
                MedicalReport.source.notin_(("demo", "sample")),
                db.or_(
                    MedicalReport.file_url.is_(None),
                    MedicalReport.file_url != "/storage/uploads/demo-report.pdf",
                ),
            )
        )
    else:
        stamp = model.reading_date if model is HealthReading else model.record_date
        query = db.session.query(model, stamp)
    query = query.filter(model.user_id == uid)
    if day:
        query = query.filter(stamp == day)
    else:
        query = query.filter(stamp <= date.fromisoformat(demo_store.today_str()))
    order = [stamp.desc()]
    if model is HealthReading:
        order.append(model.reading_time.desc())
    return query.order_by(*order, model.id.desc()).limit(501)


def _evidence(row, day, text, keywords, facts=None):
    return Evidence(
        row.__tablename__, str(row.id), f"{day} {text}", keywords, day, facts
    )


def _measurements(uid, day, topics):
    wanted = topics & CLINICAL
    body_days = set()
    for model in (BodyMeasurement, HealthReading, VitalRecord):
        for row, stamp in _rows(model, uid, day):
            ignore = set()
            if model is BodyMeasurement:
                body_days.add(stamp)
            if model is VitalRecord:
                if row.measured_at and row.measured_at.date() != stamp:
                    continue
                ignore.update(row.demo_fields or [])
                if stamp in body_days:
                    ignore.add("weight_kg")
                if row.demo_fields is None:
                    seed = _legacy_defaults(
                        row, stamp, demo_store.store.vitals_by_record_id
                    )
                    if (
                        seed
                        and db.session.scalar(db.select(User.openid).filter_by(id=uid))
                        == "demo-openid"
                    ):
                        ignore.update(
                            k
                            for k in LIMITS
                            if float(getattr(row, k) or 0) == seed.get(k)
                        )
            context = SCENES.get(getattr(row, "context", ""), "")
            values = []
            for key, (label, unit) in METRICS.items():
                value = getattr(row, key, None)
                if value is None or key in ignore:
                    continue
                if key in LIMITS and not LIMITS[key][0] <= value <= LIMITS[key][1]:
                    continue
                if key == "glucose" and context in ("空腹", "餐后"):
                    label = context + label
                if wanted and not _matches(wanted, label):
                    continue
                values.append(f"{label} {_text(value)} {unit}")
            if values:
                kind = "体测" if model is BodyMeasurement else "测量"
                clock = getattr(row, "reading_time", None) or ""
                text = f"{clock} {context}{kind} " + "，".join(values)
                yield _evidence(row, stamp, text.strip(), kind + " " + " ".join(values))


def _matches(wanted, text):
    actual = _topics(text)
    return bool(wanted & actual or any(GROUPS.get(t, set()) & actual for t in wanted))


def _reports(uid, day, topics):
    flags = {
        "high": "偏高",
        "low": "偏低",
        "abnormal": "异常",
        "normal": "正常",
        "unknown": "未判定",
    }
    for row, stamp in _rows(ReportIndicator, uid, day):
        name = f"{row.indicator_name} {row.indicator_code or ''}".strip()
        if topics & CLINICAL and not _matches(topics & CLINICAL, name):
            continue
        if "异常" in topics and row.result_status not in ("high", "low", "abnormal"):
            continue
        status = flags.get(row.result_status, "未判定")
        reference = f"，参考范围 {row.reference_range}" if row.reference_range else ""
        text = f"报告#{row.report_id} {name} {row.value} {row.unit or ''}（{status}）{reference}"
        yield _evidence(row, stamp, _shorten(text, 360), f"报告 {name} {status}")


def _nutrition_text(summary, fields):
    parts = []
    for field in fields:
        if field in summary.get("missing", []) or summary.get(field) is None:
            parts.append(NUTRIENTS[field] + "待补")
        else:
            parts.append(
                f"{NUTRIENTS[field]} {_text(summary[field])} {'kcal' if field == 'calories' else 'g'}"
            )
    return "，".join(parts)


def _meals(uid, day, topics):
    fields = [f for f in NUTRIENTS if NUTRIENTS[f] in topics] or list(NUTRIENTS)
    grouped = {}
    kinds = set(MEAL_NAMES.values()) & topics
    for row, stamp in _rows(MealRecord, uid, day):
        label = MEAL_NAMES.get(row.meal_type, "加餐")
        if kinds and label not in kinds:
            continue
        grouped.setdefault(stamp, []).append((label, row))
    for stamp, entries in grouped.items():
        foods = [
            food for _, r in entries for food in (DailyRepository._foods(r) or [{}])
        ]
        labels = "、".join(dict.fromkeys(name for name, _ in entries))
        names = "、".join(str(food.get("name", ""))[:40] for food in foods[:12])
        desc = _nutrition_text(nutrition.summarize(foods), fields)
        if len(entries) >= 501:
            continue
        yield _evidence(
            entries[0][1],
            stamp,
            f"{labels}（{names}）已记合计 {desc}",
            f"饮食 {labels} {names} {desc}",
        )


def _workouts(uid, day):
    for row, stamp in _rows(Workout, uid, day):
        moves = []
        for ex in row.exercises or []:
            name = ex.get("name", "")
            sets = ex.get("sets") or []
            details = []
            for entry in sets[:6]:
                if entry.get("reps"):
                    side = "单侧" if ex.get("mode") == "per_side" else ""
                    details.append(
                        f"{side}{entry.get('weight_kg', 0)} kg × {entry['reps']} 次"
                    )
            moves.append(f"{name} {len(sets)}组 " + "、".join(details))
        text = f"{row.name} {row.duration_min}分钟，训练总容量 {_text(row.volume_kg)} kg，活动消耗估算 {_text(row.active_kcal)} kcal。"
        yield _evidence(
            row,
            stamp,
            text + _shorten("；".join(moves), 360),
            "运动 训练 容量 消耗 热量 " + text + " ".join(moves),
        )


# Remove conversational framing only at the edges, before deciding whether
# "我" refers to a personal diary or is just part of "我想知道…".
def _food_question(query):
    query = re.sub(
        r"^(?:(?:请问(?:一下)?|我想(?:问问|问一下|问|知道|了解)|能不能告诉我|可以告诉我|告诉我|帮我查(?:一下|查)?)[，,：:\s]*)+",
        "", query.strip(),
    )
    query = re.sub(r"[呢啊呀吗嘛吧哦啦？?！!，,。~～\s]+$", "", query)
    return re.sub(r"多[杀勺]$", "多少", query)


def _public(query, topics):
    if "公告" in topics:
        for row in (
            Announcement.query.filter_by(publish_status="published")
            .order_by(Announcement.id.desc())
            .limit(24)
        ):
            text = _shorten(f"{row.title} {row.content}", 350)
            yield Evidence("announcements", str(row.id), text, "公告 " + text)
    if (
        topics & CLINICAL
        or "报告" in topics
        or "运动" in topics
        or not topics.intersection(NUTRIENTS.values())
    ):
        return
    portion = r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十百半]+)\s*(?:千克|公斤|克|kg|g|碗|个|份|杯|毫升|ml|片|根)半?"
    amount = re.search(portion, query, re.IGNORECASE)
    name = re.sub(
        r"(?:每)?" + portion,
        "",
        query,
        flags=re.IGNORECASE,
    )
    name = re.sub(
        r"我想知道|我想问|今天|今日|昨天|我|吃了?|请问|查询|大约|大概|多少|能量|卡路里|千卡|大卡|热量|营养成分|蛋白质|膳食纤维|碳水化合物|碳水|脂肪|含糖量|总糖|盐分|食盐|有|的|含|是|[？?，。 ]",
        "",
        name,
    ).strip()
    if not name or len(name) > 48 or name in ("我", "今天", "最近", "公告"):
        return
    entry, _, choices = nutrition.lookup(name, "", nutrition.custom_entries())
    fields = [f for f in NUTRIENTS if NUTRIENTS[f] in topics] or list(NUTRIENTS)
    for item in [entry] if entry else choices[:3]:
        if not entry and nutrition.key(name) not in nutrition.key(item["name"]):
            continue
        unit = "每100 g 可食部"
        nutrients = item["per100"]
        if entry and amount:
            grams, note = parse_amount(amount[0], item["portions"])
            if grams:
                unit = f"{grams:g} g 可食部，按份量估算"
                nutrients = {
                    key: round(float(value) * grams / 100, 4)
                    if value is not None
                    else None
                    for key, value in nutrients.items()
                }
            else:
                unit = note + " 以下按每100 g 可食部"
        desc = _nutrition_text(nutrients, fields)
        prefix = "候选食物，请核对品种。" if not entry else ""
        text = f"{prefix}{item['name']} {unit}，{desc}（{item['source']}）"
        yield Evidence(
            "nutrition_catalogue", str(item["food_id"]), text, name + " " + text
        )


def ranked_answer(user_id, content, use_daily_context=True, related_date=None):
    if not isinstance(use_daily_context, bool):
        raise TypeError("use_daily_context 必须是布尔值")
    today = date.fromisoformat(demo_store.today_str())
    day = date.fromisoformat(related_date) if related_date else None
    explicit = re.search(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)", content)
    query = content.strip()
    if explicit:
        try:
            day = date.fromisoformat(explicit[1])
        except ValueError:
            return _reply([], "请核对查询日期。")
        query = query.replace(explicit[1], "")
    elif "昨天" in content or "昨日" in content:
        day = today - timedelta(days=1)
    elif "今天" in content or "今日" in content:
        day = today
    elif any(word in content for word in ("最近", "历史", "上次")) or (
        "报告" in content and day == today
    ):
        day = None
    topics = _topics(query)
    if re.search("诊断|吃什么药|药量|停药|加药|减药|用药剂量|处方|确诊", query):
        return _reply(
            [], "这里仅支持查询健康记录，无法提供诊断或调整药物，请咨询医生。"
        )
    food_query = _food_question(query) if topics.intersection(NUTRIENTS.values()) else query
    public = (
        []
        if re.search("我|今天|今日|昨天|最近|记录|餐|吃了|摄入", food_query)
        and not re.search(r"[0-9一二两三四五六七八九十百半]\s*(?:千克|公斤|克|kg|g|碗|个|份|杯|毫升|ml|片|根)", query, re.I)
        else list(_public(food_query, topics))
    )
    from app.services.semantic import intent, rerank
    # Retrieve only from the same authorized/date-filtered SQL queries.
    match = intent(query) if use_daily_context and not public else None
    inferred = bool(match and not topics and match[2] >= 0.75)
    if inferred:
        topics.add(match[1])
        query += " " + match[1]
    personal = []
    if use_daily_context:
        if "报告" in topics or "异常" in topics and not topics & CLINICAL:
            personal.extend(_reports(user_id, day, topics))
        elif topics & (CLINICAL | {"测量", "体测"}):
            personal.extend(_measurements(user_id, day, topics))
            personal.extend(_reports(user_id, day, topics))
        elif topics & ({"运动"} | set(SPORTS.values())) or re.search(
            "组数|下拉|跑步|深蹲|卧推|硬拉|练了|训练容量", query
        ):
            personal.extend(_workouts(user_id, day))
        elif (
            topics & ({"饮食"} | set(NUTRIENTS.values()) | set(MEAL_NAMES.values()))
            and not public
        ):
            personal.extend(_meals(user_id, day, topics))
        elif not public:
            personal.extend(_workouts(user_id, day))
    ranked = _rank(query, personal + public)
    hybrid = bool(match and ranked and (inferred or len(ranked) > 1))
    chosen = (rerank(match[0], ranked) if hybrid else ranked)[:3]
    if not chosen:
        msg = (
            "没有找到匹配的已保存记录，请核对日期或补充记录。"
            if use_daily_context
            else "个人记录检索已关闭，未找到匹配的公开资料。"
        )
        return dict(_reply([], msg), empty_search=True)
    return dict(_reply(chosen, "以下来自已保存的记录或食物成分表，仅供核对。"), semantic=hybrid)


def _reply(chosen, intro):
    items = [
        {
            "position": "relevant",
            "source": doc.source,
            "source_id": doc.source_id,
            "content": doc.content,
        }
        for doc in chosen
    ]
    return {
        "collection": "local_health_records",
        "mode": "local_ranked",
        "items": items,
        "content": "\n".join(
            [intro] + [f"{i}. {doc.content}" for i, doc in enumerate(chosen, 1)]
        ),
    }
