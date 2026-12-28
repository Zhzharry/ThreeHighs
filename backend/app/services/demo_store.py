from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

from app.extensions import db
from app.models.state import AppState


CN_TZ = timezone(timedelta(hours=8))


def now_iso():
    return datetime.now(CN_TZ).replace(microsecond=0).isoformat()


def today_str():
    return datetime.now(CN_TZ).date().isoformat()


def parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


def parse_month(value):
    return datetime.strptime(value, "%Y-%m").date()


def mask_phone(phone):
    if not phone or len(phone) < 7:
        return phone
    return f"{phone[:3]}****{phone[-4:]}"


class DemoStore:
    """First-version seed/import source plus deterministic demo AI responses."""

    def __init__(self):
        self.user = {
            "id": 1,
            "openid": "demo-openid",
            "username": "李明",
            "nickname": "李明",
            "avatar_url": "",
            "age": 56,
            "phone": "13812340926",
            "role": "user",
            "status": 1,
            "created_at": "2026-08-01T09:00:00+08:00",
            "updated_at": now_iso(),
        }
        self.health_profile = {
            "gender": "男",
            "age": 56,
            "height_cm": 172,
            "weight_kg": 74,
            "bmi": 25.1,
            "disease_type": "高血压 + 高血糖",
            "medical_history": "轻度脂肪肝",
            "chronic_types": ["hypertension", "diabetes"],
            "medication": "二甲双胍、氨氯地平",
            "medications": "二甲双胍、氨氯地平",
            "updated_at": now_iso(),
        }
        self.settings = {
            "alert_push_enabled": True,
            "daily_record_reminder_enabled": True,
            "daily_record_reminder_time": "20:30",
        }
        self.domain_migrations = {}

        self._next_record_id = 101
        self._next_task_id = 1001
        self._next_template_id = 21
        self._next_template_item_id = 201
        self._next_vital_id = 301
        self._next_meal_id = 401
        self._next_report_id = 601
        self._next_indicator_id = 701
        self._next_alert_id = 501
        self._next_conversation_id = 801
        self._next_message_id = 9001
        self._next_food_id = 10001
        self._next_announcement_id = 11001

        self.daily_records_by_date = {}
        self.daily_records_by_id = {}
        self.vitals_by_record_id = {}
        self.meals_by_record_id = {}
        self.alerts = {}
        self.task_templates = []
        self.tasks_by_record_id = {}
        self.reports = {}
        self.indicators_by_report_id = {}
        self.conversations = {}
        self.messages_by_conversation_id = {}
        self.food_items = {}
        self.announcements = {}

        self._seed()

    def load_persisted_state(self):
        state = db.session.get(AppState, "demo-store-v1")
        if not state or not state.payload:
            return False

        payload = deepcopy(state.payload)
        integer_key_maps = {
            "daily_records_by_id",
            "vitals_by_record_id",
            "meals_by_record_id",
            "alerts",
            "tasks_by_record_id",
            "reports",
            "indicators_by_report_id",
            "conversations",
            "messages_by_conversation_id",
            "food_items",
            "announcements",
        }
        for name in integer_key_maps:
            if name in payload:
                payload[name] = {int(key): value for key, value in payload[name].items()}
        self.__dict__.update(payload)
        self.daily_records_by_date = {
            record["record_date"]: record for record in self.daily_records_by_id.values()
        }
        return True

    def persist(self):
        payload = deepcopy(self.__dict__)
        # Migrated records are owned by domain tables. Keeping them out of
        # app_state prevents two writable sources of truth while preserving
        # the source data until each one-time import has completed.
        migrations = payload.get("domain_migrations", {})
        if migrations.get("reference-repositories-v1"):
            payload.pop("food_items", None)
            payload.pop("announcements", None)
        if migrations.get("user-repositories-v1"):
            payload.pop("user", None)
            payload.pop("health_profile", None)
            payload.pop("settings", None)
        if migrations.get("daily-repositories-v1"):
            payload.pop("daily_records_by_date", None)
            payload.pop("daily_records_by_id", None)
            payload.pop("vitals_by_record_id", None)
            payload.pop("meals_by_record_id", None)
        if migrations.get("task-alert-repositories-v1"):
            payload.pop("task_templates", None)
            payload.pop("tasks_by_record_id", None)
            payload.pop("alerts", None)
        if migrations.get("report-repositories-v1"):
            payload.pop("reports", None)
            payload.pop("indicators_by_report_id", None)
        if migrations.get("ai-repositories-v1"):
            payload.pop("conversations", None)
            payload.pop("messages_by_conversation_id", None)
        completed_migrations = {
            "reference-repositories-v1",
            "user-repositories-v1",
            "daily-repositories-v1",
            "task-alert-repositories-v1",
            "report-repositories-v1",
            "ai-repositories-v1",
        }
        if completed_migrations.issubset({key for key, value in migrations.items() if value}):
            payload = {"domain_migrations": migrations}
        state = db.session.get(AppState, "demo-store-v1")
        if state is None:
            state = AppState(key="demo-store-v1", payload=payload, updated_at=datetime.now(CN_TZ))
            db.session.add(state)
        else:
            state.payload = payload
            state.updated_at = datetime.now(CN_TZ)
        db.session.commit()

    def _seed(self):
        current_date = today_str()
        previous_date = (parse_date(current_date) - timedelta(days=1)).isoformat()

        old_template = self._create_template(
            effective_from="2026-08-01",
            effective_to=(parse_date(current_date) - timedelta(days=1)).isoformat(),
            items=["晨间血压", "空腹血糖", "三餐饮食", "晚间复测", "用药打卡"],
            active=False,
        )
        current_template = self._create_template(
            effective_from=current_date,
            effective_to=None,
            items=["晨间血压", "空腹血糖", "三餐饮食", "晚间复测"],
            active=True,
        )

        previous_record = self._create_daily_record(previous_date, generate_tasks=False)
        self._generate_tasks(previous_record["id"], previous_date, old_template, force=True)
        for task in self.tasks_by_record_id[previous_record["id"]]:
            task["is_done"] = True
            task["completed_at"] = f"{previous_date}T20:10:00+08:00"
        self._recalculate_completion(previous_record["id"])

        today_record = self._create_daily_record(current_date, generate_tasks=False)
        self._generate_tasks(today_record["id"], current_date, current_template, force=True)
        for task in self.tasks_by_record_id[today_record["id"]][:3]:
            task["is_done"] = True
            task["completed_at"] = f"{current_date}T08:30:00+08:00"
        self._recalculate_completion(today_record["id"])

        self.vitals_by_record_id[today_record["id"]] = {
            "id": self._take("vital"),
            "daily_record_id": today_record["id"],
            "systolic_pressure": 138,
            "diastolic_pressure": 86,
            "fasting_glucose": 6.8,
            "postprandial_glucose": 8.4,
            "measured_at": f"{current_date}T08:20:00+08:00",
        }
        self.vitals_by_record_id[previous_record["id"]] = {
            "id": self._take("vital"),
            "daily_record_id": previous_record["id"],
            "systolic_pressure": 132,
            "diastolic_pressure": 84,
            "fasting_glucose": 6.2,
            "postprandial_glucose": 7.6,
            "measured_at": f"{previous_date}T08:15:00+08:00",
        }

        for sample in self.vitals_by_record_id.values():
            sample["demo_fields"] = [
                "systolic_pressure",
                "diastolic_pressure",
                "fasting_glucose",
                "postprandial_glucose",
            ]

        self.meals_by_record_id[today_record["id"]] = [
            {
                "id": self._take("meal"),
                "meal_type": "breakfast",
                "meal_name": "早餐",
                "foods": [
                    {
                        "name": "燕麦粥",
                        "amount": "1 碗",
                        "calories": 180,
                        "sugar": 3.2,
                        "fat": 2.1,
                        "salt": 0.3,
                    },
                    {
                        "name": "鸡蛋",
                        "amount": "1 个",
                        "calories": 70,
                        "sugar": 0.2,
                        "fat": 5.0,
                        "salt": 0.2,
                    },
                ],
            },
            {
                "id": self._take("meal"),
                "meal_type": "lunch",
                "meal_name": "午餐",
                "foods": [
                    {
                        "name": "糙米饭",
                        "amount": "半碗",
                        "calories": 120,
                        "sugar": 1.1,
                        "fat": 0.8,
                        "salt": 0.1,
                    },
                    {
                        "name": "清蒸鱼",
                        "amount": "1 份",
                        "calories": 220,
                        "sugar": 0.1,
                        "fat": 8.5,
                        "salt": 0.8,
                    },
                ],
            },
        ]

        alert_id = self._take("alert")
        self.alerts[alert_id] = {
            "id": alert_id,
            "alert_type": "glucose",
            "source_type": "vital",
            "source_id": self.vitals_by_record_id[today_record["id"]]["id"],
            "date": current_date,
            "level": "medium",
            "risk_level": "medium",
            "title": "空腹血糖偏高",
            "description": "建议晚餐减少精制碳水，饭后散步 20-30 分钟。",
            "content": "空腹血糖 6.8 mmol/L，建议关注晚餐结构。",
            "is_read": False,
            "created_at": f"{current_date}T08:40:00+08:00",
        }

        conversation = self._seed_conversation("使用帮助", "manual", current_date)
        self._add_message(conversation["conversation_id"], "user", "如何查看我的记录？")
        self._add_message(
            conversation["conversation_id"],
            "assistant",
            "这是示例会话。请在每日记录中点击日期查看历史，新的提问将从数据库摘取最多三条记录。",
        )

        self._create_food("糙米饭", "主食", "100g", 116, 0.4, 0.9, 0.02)
        self._create_food("燕麦粥", "主食", "100g", 68, 0.7, 1.4, 0.01)
        self._create_announcement("夏季血压管理提醒", "高温天气请注意补水，按时测量血压。", True)

    def _take(self, name):
        attr = f"_next_{name}_id"
        value = getattr(self, attr)
        setattr(self, attr, value + 1)
        return value

    def _create_template(self, effective_from, effective_to, items, active):
        template = {
            "id": self._take("template"),
            "template_id": self._next_template_id - 1,
            "user_id": 1,
            "version_no": len(self.task_templates) + 1,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "is_active": active,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "items": [],
        }
        for index, task_name in enumerate(items, start=1):
            template["items"].append(
                {
                    "id": self._take("template_item"),
                    "task_name": task_name,
                    "sort_order": index,
                    "is_required": True,
                    "created_at": now_iso(),
                }
            )
        self.task_templates.append(template)
        return template

    def _create_daily_record(self, record_date, generate_tasks=True):
        if record_date in self.daily_records_by_date:
            return self.daily_records_by_date[record_date]
        record = {
            "id": self._take("record"),
            "user_id": 1,
            "record_date": record_date,
            "completion_rate": 0,
            "health_score": None,
            "summary": "",
            "note": "",
            "mood": "平稳",
            "status": "editing",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        self.daily_records_by_date[record_date] = record
        self.daily_records_by_id[record["id"]] = record
        self.meals_by_record_id.setdefault(record["id"], [])
        if generate_tasks:
            self._generate_tasks(record["id"], record_date)
        return record

    def _effective_template(self, record_date):
        target = parse_date(record_date)
        candidates = []
        for template in self.task_templates:
            start = parse_date(template["effective_from"])
            end = parse_date(template["effective_to"]) if template["effective_to"] else None
            if start <= target and (end is None or target <= end):
                candidates.append(template)
        if not candidates:
            return self._create_template(
                record_date, None, ["晨间血压", "空腹血糖", "三餐饮食"], True
            )
        return sorted(candidates, key=lambda item: item["version_no"])[-1]

    def _generate_tasks(
        self, record_id, record_date, template=None, force=False, preserve_by_name=None
    ):
        if self.tasks_by_record_id.get(record_id) and not force:
            return self.tasks_by_record_id[record_id]
        template = template or self._effective_template(record_date)
        preserve_by_name = preserve_by_name or {}
        tasks = []
        for item in sorted(template["items"], key=lambda row: row["sort_order"]):
            preserved = preserve_by_name.get(item["task_name"], {})
            is_done = bool(preserved.get("is_done", False))
            tasks.append(
                {
                    "id": self._take("task"),
                    "daily_record_id": record_id,
                    "user_id": 1,
                    "record_date": record_date,
                    "template_id": template["id"],
                    "template_item_id": item["id"],
                    "task_name": item["task_name"],
                    "task_name_snapshot": item["task_name"],
                    "is_done": is_done,
                    "completed_at": preserved.get("completed_at") if is_done else None,
                    "sort_order": item["sort_order"],
                    "created_at": now_iso(),
                    "updated_at": now_iso(),
                }
            )
        self.tasks_by_record_id[record_id] = tasks
        self._recalculate_completion(record_id)
        return tasks

    def _recalculate_completion(self, record_id, user_id=1):
        tasks = self.tasks_by_record_id.get(record_id, [])
        completion = (
            round(sum(1 for task in tasks if task["is_done"]) / len(tasks) * 100) if tasks else 0
        )
        shadow = self.daily_records_by_id.get(record_id)
        if shadow:
            shadow["completion_rate"] = completion
            shadow["updated_at"] = now_iso()

    def daily_payload(self, record_date=None, create=True, user_id=1, *, exclusive=False):
        from app.repositories import DailyRepository, TaskRepository

        record_date = record_date or today_str()
        record = None if exclusive else DailyRepository.get_by_date(record_date, user_id)
        tasks = TaskRepository.serialize_tasks(record.id, user_id) if record else []
        if create and not tasks:
            record = DailyRepository.get_or_create(record_date, user_id, exclusive=exclusive)
            if record is None:
                return None
            tasks = TaskRepository.ensure_tasks(record)
            db.session.commit()
        if record is None:
            return None
        return {
            "record": DailyRepository.serialize_record(record),
            "tasks": tasks,
            "vitals": DailyRepository.get_vital(record.id, user_id),
            "nutrition": DailyRepository.nutrition_summary(record.id, user_id),
            "alerts": self.list_alerts(record_date, user_id),
        }

    def serialize_record(self, record):
        return {
            "id": record["id"],
            "record_date": record["record_date"],
            "completion_rate": record["completion_rate"],
            "health_score": record.get("health_score"),
            "summary": record.get("summary"),
            "note": record.get("note", ""),
            "mood": record.get("mood", ""),
            "status": record.get("status", "editing"),
            "created_at": record["created_at"],
            "updated_at": record["updated_at"],
        }

    def serialize_tasks(self, record_id, user_id=1):
        from app.repositories import TaskRepository

        return TaskRepository.serialize_tasks(record_id, user_id)

    def get_record_by_id(self, record_id, user_id=1):
        from app.repositories import DailyRepository

        row = DailyRepository.get_by_id(record_id, user_id)
        return DailyRepository.serialize_record(row) if row else None

    def update_daily_record(self, record_id, payload, user_id=1):
        from app.repositories import DailyRepository

        return DailyRepository.update(record_id, payload, user_id)

    def calendar_marks(self, month, user_id=1):
        from app.repositories import DailyRepository

        return DailyRepository.calendar_marks(month, user_id)

    def update_vitals(self, record_id, payload, user_id=1):
        from app.repositories import DailyRepository

        record, current = DailyRepository.update_vital(record_id, payload, user_id)
        if not record:
            return None
        risk_level = self._vital_risk(current)
        self._sync_vital_alerts(record, current, user_id)
        return {
            **deepcopy(current),
            "risk_level": risk_level,
            "advice": "部分读数触发记录提醒，请核对测量值。"
            if risk_level != "low"
            else "数据已保存。记录提醒不代表医疗判断。",
        }

    def _sync_vital_alerts(self, record, vitals, user_id):
        from app.repositories import AlertRepository

        AlertRepository.sync_vitals(record, vitals, user_id)

    def _vital_risk(self, vitals):
        from app.services.health_rules import risk
        return risk(vitals)

    def nutrition_summary(self, record_id, user_id=1):
        from app.repositories import DailyRepository

        return DailyRepository.nutrition_summary(record_id, user_id)

    def get_meals(self, record_id, user_id=1):
        from app.repositories import DailyRepository

        return DailyRepository.get_meals(record_id, user_id)

    def add_meal(self, record_id, payload, user_id=1):
        from app.repositories import DailyRepository

        return DailyRepository.add_meal(record_id, payload, user_id)

    def update_meal(self, meal_id, payload, user_id=1):
        from app.repositories import DailyRepository

        return DailyRepository.update_meal(meal_id, payload, user_id)

    def delete_meal(self, meal_id, user_id=1):
        from app.repositories import DailyRepository

        return DailyRepository.delete_meal(meal_id, user_id)

    def get_current_template(self, record_date, user_id=1):
        from app.repositories import TaskRepository

        return TaskRepository.current_template(record_date, user_id)

    def update_template(self, effective_date, items, user_id=1):
        from app.repositories import TaskRepository

        template = TaskRepository.update_template(effective_date, items, user_id)
        return TaskRepository.serialize_template(template)

    def generate_tasks_for_record(self, record_id, record_date=None, user_id=1):
        from app.repositories import TaskRepository

        generated = TaskRepository.generate(record_id, record_date, user_id)
        if generated is None:
            return None
        return {"record_id": record_id, "generated_count": generated}

    def update_task(self, task_id, is_done, user_id=1):
        from app.repositories import TaskRepository

        return TaskRepository.update_task(task_id, is_done, user_id)

    def trends(self, range_value="7d", user_id=1, start_date=None, end_date=None):
        from app.services.forecast import vital_trends

        return vital_trends(
            user_id,
            parse_date(today_str()),
            range_value,
            start_date,
            end_date,
            self.vitals_by_record_id,
        )

    def predictions(self, days=7, user_id=1):
        from app.services.forecast import forecast

        history = self.trends("30d", user_id)
        return forecast(history["points"], parse_date(history["end_date"]), days)

    def list_alerts(self, record_date=None, user_id=1):
        from app.repositories import AlertRepository

        return AlertRepository.list(record_date, user_id)

    def mark_alert_read(self, alert_id, user_id=1):
        from app.repositories import AlertRepository

        return AlertRepository.mark_read(alert_id, user_id)

    def upload_report(self, file_name, file_type, source, report_date, file_url, user_id=1, digest=None):
        from app.repositories import ReportRepository

        return ReportRepository.upload(
            file_name, file_type, source, report_date or today_str(), file_url, user_id, digest
        )

    def start_recognition(self, report_id, user_id=1):
        from app.repositories import ReportRepository

        return ReportRepository.start(report_id, user_id)

    def report_progress(self, report_id, user_id=1):
        from app.repositories import ReportRepository

        return ReportRepository.progress(report_id, user_id)

    def report_detail(self, report_id, user_id=1):
        from app.repositories import ReportRepository

        row = ReportRepository.get(report_id, user_id)
        return ReportRepository.detail(row) if row else None

    def report_history(self, page, page_size, user_id=1):
        from app.repositories import ReportRepository

        return ReportRepository.history(page, page_size, user_id)

    def report_indicators(self, report_id, user_id=1):
        from app.repositories import ReportRepository

        return ReportRepository.indicators(report_id, user_id)

    def update_report_indicators(self, report_id, indicators, user_id=1):
        from app.repositories import ReportRepository

        return ReportRepository.update_indicators(report_id, indicators, user_id)

    def confirm_report(self, report_id, review_note="", user_id=1):
        from app.repositories import ReportRepository

        return ReportRepository.confirm(report_id, review_note, user_id)

    def delete_report(self, report_id, user_id=1):
        from app.repositories import ReportRepository

        return ReportRepository.delete(report_id, user_id)

    def review_report(self, report_id, payload):
        from app.repositories import ReportRepository

        return ReportRepository.review(report_id, payload)

    def batch_review_reports(self, report_ids, status, review_note=""):
        from app.repositories import ReportRepository

        return ReportRepository.batch_review(report_ids, status, review_note)

    def quick_questions(self):
        return ["今天血压是多少", "报告有哪些异常", "最近的训练容量", "150克米饭热量"]

    @staticmethod
    def valid_ai_date(value):
        if not isinstance(value, str) or len(value) != 10:
            return False
        try:
            return date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False

    def ai_context_today(self, record_date, user_id=1):
        # daily_payload can generate daily records and tasks. This view is read-only.
        from app.services.forecast import daily_measurements
        day = parse_date(record_date)
        values = daily_measurements(user_id, day, day, self.vitals_by_record_id)
        vitals = {}
        for (_,field), series in values.items():
            mean = round(sum(series)/len(series),3)
            vitals[field] = int(mean) if mean.is_integer() else mean
        cards = []
        for field, label, unit in (
            ("fasting_glucose", "空腹血糖", "mmol/L"),
            ("systolic_pressure", "收缩压", "mmHg"),
        ):
            value = vitals.get(field)
            if value is not None:
                cards.append(
                    {
                        "label": label,
                        "value": str(value),
                        "unit": unit,
                        "level": self._vital_risk({field: value}),
                    }
                )
        summary = "，".join(f"{card['label']}{card['value']} {card['unit']}" for card in cards)
        return {
            "date": record_date,
            "risk_cards": cards,
            "summary": summary or "当日暂无空腹血糖或收缩压记录。",
        }

    def create_conversation(self, title, source=None, related_date=None, user_id=1):
        from app.repositories import AiRepository

        return AiRepository.create(title, source, related_date, user_id)

    def _seed_conversation(self, title, source, related_date, user_id=1):
        conversation = {
            "id": self._take("conversation"),
            "conversation_id": self._next_conversation_id - 1,
            "user_id": user_id,
            "title": title or "健康问答",
            "source": source or "manual",
            "related_date": related_date,
            "summary": "",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        self.conversations[conversation["id"]] = conversation
        self.messages_by_conversation_id[conversation["id"]] = []
        return {
            "conversation_id": conversation["id"],
            "title": conversation["title"],
            "created_at": conversation["created_at"],
        }

    def list_conversations(self, page, page_size, user_id=1):
        from app.repositories import AiRepository

        return AiRepository.list(page, page_size, user_id)

    def list_messages(self, conversation_id, user_id=1):
        from app.repositories import AiRepository

        return AiRepository.messages(conversation_id, user_id)

    def send_message(
        self, conversation_id, content, use_daily_context=True, related_date=None, user_id=1,
        retrieval_mode='legacy',cloud_consent=False,context_ids=(),
    ):
        from app.repositories import AiRepository
        from app.services.rag_demo import RagDemoService

        conversation = AiRepository.get(conversation_id, user_id)
        if conversation is None:
            return None
        if cloud_consent or retrieval_mode == "relevant":
            from app.services.coach import coach
            history = []
            if cloud_consent and context_ids:
                try:
                    history = AiRepository.recent_context(conversation, context_ids, use_daily_context)
                except Exception as exc:
                    from flask import current_app
                    db.session.rollback()
                    current_app.logger.warning("AI context unavailable (%s)", type(exc).__name__)
            rag_result = coach(user_id, content, use_daily_context, related_date, cloud_consent, history)
            # History stores text only. Preserve source labels without storing extra
            # health records, and keep the model's input independent of UI labels.
            if rag_result["mode"] == "local_ranked" and rag_result["items"]:
                labels = {
                    "health_readings": "三高测量", "workouts": "训练记录",
                    "body_measurements": "体测", "meal_records": "饮食记录",
                    "nutrition_catalogue": "食物成分表", "vital_records": "血压血糖",
                    "report_indicators": "报告指标", "announcements": "公告",
                }
                rag_result["content"] = "\n\n".join(
                    f"相关资料 {i} · {labels.get(hit['source'], '资料库')}\n{hit['content']}"
                    for i, hit in enumerate(rag_result["items"], 1)
                )
        else:
            rag_result = RagDemoService.answer(user_id, content, use_daily_context=use_daily_context)
        user_message, assistant_message = AiRepository.add_exchange(
            conversation, content, rag_result["content"]
        )
        return {
            **({"draft":rag_result["draft"]} if rag_result.get("draft") else {}),
            **({"total_tokens":rag_result["total_tokens"]} if "total_tokens" in rag_result else {}),
            **({"provider_status":rag_result["provider_status"]} if "provider_status" in rag_result else {}),
            "user_message": user_message,
            "assistant_message": assistant_message,
            "retrieval": {
                "collection": rag_result["collection"],
                "mode": rag_result["mode"],
                "hit_count": len(rag_result["items"]),
                "items": rag_result["items"],
            },
        }

    def _add_message(self, conversation_id, role, content):
        message = {
            "id": self._take("message"),
            "role": role,
            "content": content,
            "created_at": now_iso(),
        }
        self.messages_by_conversation_id.setdefault(conversation_id, []).append(message)
        return deepcopy(message)

    def delete_conversation(self, conversation_id, user_id=1):
        from app.repositories import AiRepository

        return AiRepository.delete(conversation_id, user_id)

    def get_profile(self, user_id=1):
        from app.repositories import UserRepository

        return UserRepository.get_profile(user_id)

    def update_profile(self, payload, user_id=1):
        from app.repositories import UserRepository

        return UserRepository.update_profile(payload, user_id)

    def update_health_profile(self, payload, user_id=1):
        from app.repositories import UserRepository

        return UserRepository.update_health_profile(payload, user_id)

    def get_settings(self, user_id=1):
        from app.repositories import UserRepository

        return UserRepository.get_settings(user_id)

    def update_settings(self, payload, user_id=1):
        from app.repositories import UserRepository

        return UserRepository.update_settings(payload, user_id)

    def admin_users(self, page, page_size, keyword=None):
        from app.repositories import UserRepository

        return UserRepository.admin_users(page, page_size, keyword)

    def admin_user_detail(self, user_id):
        from app.repositories import UserRepository

        return UserRepository.admin_user_detail(user_id)

    def update_admin_user(self, user_id, payload):
        from app.repositories import UserRepository

        return UserRepository.update_admin_user(user_id, payload)

    def admin_reports(self, page, page_size, status=None):
        from app.repositories import ReportRepository

        return ReportRepository.admin_list(page, page_size, status)

    def _create_food(self, name, category, unit, calories, sugar, fat, salt):
        food = {
            "id": self._take("food"),
            "name": name,
            "category": category,
            "unit": unit,
            "calories": calories,
            "sugar": sugar,
            "fat": fat,
            "salt": salt,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        self.food_items[food["id"]] = food
        return food

    def list_foods(self, page, page_size, keyword=None):
        from app.repositories import FoodRepository

        return FoodRepository.list(page, page_size, keyword)

    def create_food(self, payload):
        from app.repositories import FoodRepository

        return FoodRepository.create(payload)

    def update_food(self, food_id, payload):
        from app.repositories import FoodRepository

        return FoodRepository.update(food_id, payload)

    def delete_food(self, food_id):
        from app.repositories import FoodRepository

        return FoodRepository.delete(food_id)

    def batch_delete_foods(self, food_ids):
        from app.repositories import FoodRepository

        return FoodRepository.batch_delete(food_ids)

    def _create_announcement(self, title, content, published):
        announcement = {
            "id": self._take("announcement"),
            "title": title,
            "content": content,
            "is_published": bool(published),
            "publish_status": "published" if published else "draft",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        self.announcements[announcement["id"]] = announcement
        return announcement

    def list_announcements(self, page, page_size):
        from app.repositories import AnnouncementRepository

        return AnnouncementRepository.list(page, page_size)

    def create_announcement(self, payload):
        from app.repositories import AnnouncementRepository

        return AnnouncementRepository.create(payload)

    def update_announcement(self, announcement_id, payload):
        from app.repositories import AnnouncementRepository

        return AnnouncementRepository.update(announcement_id, payload)

    def delete_announcement(self, announcement_id):
        from app.repositories import AnnouncementRepository

        return AnnouncementRepository.delete(announcement_id)

    def batch_publish_announcements(self, announcement_ids, is_published):
        from app.repositories import AnnouncementRepository

        return AnnouncementRepository.batch_publish(announcement_ids, is_published)

    def admin_dashboard(self):
        from app.repositories import (
            AlertRepository,
            AnnouncementRepository,
            ReportRepository,
            UserRepository,
        )

        pending = ReportRepository.pending_count()
        users = UserRepository.admin_users(1, 5)["items"]
        disease_labels = {
            "hypertension": "高血压",
            "diabetes": "高血糖",
            "hyperlipidemia": "高血脂",
        }
        return {
            "stats": {
                "users": UserRepository.count(),
                "mediumHighRisk": AlertRepository.count(),
                "pendingReports": pending,
                "announcements": AnnouncementRepository.list(1, 1)["total"],
            },
            "users": [
                {
                    "name": user["nickname"] if user else "暂无用户",
                    "type": " + ".join(
                        disease_labels.get(item, item)
                        for item in (user or {}).get("chronic_types", [])
                    )
                    or "暂无",
                    "risk": "未评级",
                }
                for user in users
            ],
        }


store = DemoStore()
