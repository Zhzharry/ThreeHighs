from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from app.models import (
    Announcement,
    DailyRecord,
    FoodItem,
    HealthAlert,
    HealthProfile,
    ReportIndicator,
    MedicalReport,
    VitalRecord,
)


@dataclass(frozen=True)
class RagChunk:
    position: str
    source: str
    source_id: str
    content: str


def _text(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return str(float(value)).rstrip("0").rstrip(".")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _shorten(value, limit=220):
    text = " ".join(_text(value).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _sources(user_id, use_daily_context):
    """Keep the original concatenation order. Never query private tables in public mode."""
    if use_daily_context:
        for model, order in (
            (HealthProfile, (HealthProfile.id,)),
            (DailyRecord, (DailyRecord.record_date, DailyRecord.id)),
            (VitalRecord, (VitalRecord.measured_at, VitalRecord.id)),
            (ReportIndicator, (ReportIndicator.id,)),
            (HealthAlert, (HealthAlert.created_at, HealthAlert.id)),
        ):
            query = model.query.filter_by(user_id=user_id)
            if model is ReportIndicator:
                query = query.join(
                    MedicalReport, MedicalReport.id == ReportIndicator.report_id
                ).filter(MedicalReport.status == "completed", MedicalReport.user_id == user_id)
            yield model, query, order

    yield FoodItem, FoodItem.query, (FoodItem.id,)
    yield (
        Announcement,
        Announcement.query.filter_by(publish_status="published"),
        (
            Announcement.created_at,
            Announcement.id,
        ),
    )


def _format(row):
    if isinstance(row, HealthProfile):
        chronic_types = "、".join(row.chronic_types or []) or "未填写"
        return (
            f"健康档案：性别{row.gender or '未填写'}，年龄{_text(row.age) or '未填写'}，"
            f"BMI {_text(row.bmi) or '未填写'}，慢病类型{chronic_types}，"
            f"既往病史{row.medical_history or '未填写'}，用药{row.medication or '未填写'}。"
        )
    if isinstance(row, DailyRecord):
        return (
            f"每日记录：{_text(row.record_date)}，完成度{_text(row.completion_rate) or '未填写'}%，"
            f"健康评分{_text(row.health_score) or '未填写'}，小结{row.summary or '暂无'}。"
        )
    if isinstance(row, VitalRecord):
        return (
            f"血压血糖：收缩压{_text(row.systolic_pressure) or '未填写'}mmHg，"
            f"舒张压{_text(row.diastolic_pressure) or '未填写'}mmHg，"
            f"空腹血糖{_text(row.fasting_glucose) or '未填写'}mmol/L，"
            f"餐后血糖{_text(row.postprandial_glucose) or '未填写'}mmol/L。"
        )
    if isinstance(row, ReportIndicator):
        return (
            f"体检指标：{row.indicator_name}={row.value}{row.unit or ''}，"
            f"参考范围{row.reference_range or '未填写'}，状态{row.result_status}，风险{row.risk_level}。"
        )
    if isinstance(row, HealthAlert):
        return (
            f"异常提醒：{row.title}，风险{row.risk_level}，说明{row.description or row.content}。"
        )
    if isinstance(row, FoodItem):
        from app.repositories.reference_repository import FOOD_NUTRIENT_COLUMNS
        labels = {"calories": "热量", "carbs_g": "碳水", "protein_g": "蛋白质", "fiber_g": "膳食纤维",
                  "fat": "脂肪", "sugar": "总糖", "salt": "盐"}
        parts = [labels[field] + _text(getattr(row, attr)) + ("kcal" if field == "calories" else "g")
                 for field, attr in FOOD_NUTRIENT_COLUMNS.items() if getattr(row, attr) is not None]
        detail = "，".join(parts) or "暂无营养数据"
        return f"食物库：{row.name}，分类{row.category or '未分类'}，每{row.unit or '100g'}，{detail}。"
    if isinstance(row, Announcement):
        return f"系统公告：{row.title}。{row.content}"
    raise TypeError("不支持的检索来源")


class RagDemoService:
    """Local question answering and the original three-record demo."""

    @staticmethod
    def relevant(user_id, content, use_daily_context=True, related_date=None):
        from app.services.retrieval import ranked_answer

        return ranked_answer(user_id, content, use_daily_context, related_date)

    @staticmethod
    def retrieve(user_id, question="", use_daily_context=True):
        if not isinstance(use_daily_context, bool):
            raise ValueError("use_daily_context 必须是布尔值")

        # Treat the ordered tables as one sequence without loading their contents.
        sources = []
        total = 0
        for model, query, order in _sources(user_id, use_daily_context):
            count = query.with_entities(model.id).count()
            if count:
                sources.append((total, count, query, order))
                total += count
        if not total:
            return []

        targets = [("first", 0)]
        if total > 1:
            targets.append(("last", total - 1))
        if total > 2:
            rng = random.Random(f"{user_id}:{question}:{total}")
            targets.append(("random", rng.randrange(1, total - 1)))

        selected = []
        seen = set()
        for position, index in targets:
            for start, count, query, order in sources:
                offset = index - start
                if not 0 <= offset < count:
                    continue
                # Seek from the nearer end, reversing the tie-breaker as well.
                if offset > count // 2:
                    order = tuple(column.desc() for column in order)
                    offset = count - offset - 1
                row = query.order_by(*order).offset(offset).first()
                if row is not None and (row.__tablename__, row.id) not in seen:
                    seen.add((row.__tablename__, row.id))
                    selected.append(
                        RagChunk(position, row.__tablename__, str(row.id), _shorten(_format(row)))
                    )
                break
        return selected

    @classmethod
    def answer(cls, user_id, question="", use_daily_context=True):
        selected = cls.retrieve(user_id, question, use_daily_context)
        content = "\n".join(
            f"{index}. {item.position} | {item.source}#{item.source_id} | {item.content}"
            for index, item in enumerate(selected, start=1)
        )
        return {
            "content": content or "暂无可用资料，本次未检索到相关记录。",
            "collection": "database_demo_rag",
            "mode": "no_llm_first_last_random",
            "items": [
                {
                    "position": item.position,
                    "source": item.source,
                    "source_id": item.source_id,
                    "content": item.content,
                }
                for item in selected
            ],
        }
