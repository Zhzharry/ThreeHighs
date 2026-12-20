from flask import request
from flask_restful import Resource

from app.api.common.responses import fail, json_body, success
from app.api.common.identity import current_user_id
from app.services.demo_store import parse_date, today_str, store


def _valid_date(value):
    try:
        return parse_date(value).isoformat() == value
    except (TypeError, ValueError):
        return False


class _DailyResource(Resource):
    allow_empty_body = False

    def dispatch_request(self, *args, **kwargs):
        from flask import g

        identity = getattr(g, "identity", None)
        if identity and identity.get("role") == "admin":
            return fail("需要用户身份", 40301, 403)
        if request.method in {"POST", "PATCH", "PUT"} and (
            request.data or not self.allow_empty_body
        ):
            if not isinstance(request.get_json(silent=True), dict):
                return fail("请求体必须是 JSON 对象")
        return super().dispatch_request(*args, **kwargs)


def _meal_error(payload, *, partial=False):
    import json
    from decimal import Decimal, InvalidOperation

    if not partial or "meal_type" in payload:
        if payload.get("meal_type") not in ("breakfast", "lunch", "dinner", "extra"):
            return "meal_type 参数无效"
    if "meal_name" in payload:
        name = payload["meal_name"]
        if not isinstance(name, str) or len(name.strip()) > 30:
            return "餐次名称必须为 30 个字符以内的文本"
        payload["meal_name"] = name.strip()
    if partial and "foods" not in payload:
        return None if {"meal_type", "meal_name"} & payload.keys() else "缺少饮食字段"
    foods = payload.get("foods")
    if not isinstance(foods, list) or not foods:
        return "请至少填写一种食物"
    totals = dict.fromkeys(
        ("calories", "sugar", "fat", "salt", "protein_g", "carbs_g", "fiber_g"), Decimal(0)
    )
    for index, food in enumerate(foods, 1):
        if (
            not isinstance(food, dict)
            or not isinstance(food.get("name"), str)
            or not food["name"].strip()
        ):
            return f"第 {index} 项食物名称无效"
        food["name"] = food["name"].strip()
        if not isinstance(food.get("amount", ""), str):
            return f"第 {index} 项食物份量必须是文本"
        for key in totals:
            if key not in food:
                continue
            try:
                value = Decimal(str(food[key]))
            except InvalidOperation:
                return f"第 {index} 项 {key} 必须是数字"
            if not value.is_finite() or not 0 <= value <= Decimal("999999.99"):
                return f"第 {index} 项 {key} 超出范围"
            totals[key] += value
            if totals[key] > Decimal("999999.99"):
                return f"{key} 合计超出范围"
            food[key] = float(value)
    try:
        if len(json.dumps(foods, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 65535:
            return "食物明细过长"
    except ValueError:
        return "食物明细无效"
    return None


class DailyTodayResource(_DailyResource):
    def get(self):
        return success(store.daily_payload(today_str(), create=True, user_id=current_user_id()))


class DailyRecordsResource(_DailyResource):
    def get(self):
        record_date = request.args.get("date")
        if not record_date:
            return fail("缺少 date 参数")
        if not _valid_date(record_date):
            return fail("date 格式必须为 YYYY-MM-DD")
        data = store.daily_payload(
            record_date, create=record_date == today_str(), user_id=current_user_id()
        )
        if data is None:
            return fail("该日期暂无记录", 40401, 404)
        return success(data)

    def post(self):
        payload = json_body()
        record_date = payload.get("date")
        if not record_date:
            return fail("缺少 date 参数")
        if not _valid_date(record_date):
            return fail("date 格式必须为 YYYY-MM-DD")
        if record_date > today_str():
            return fail("不能创建未来日期的健康记录")
        user_id = current_user_id()
        data = store.daily_payload(record_date, create=True, user_id=user_id, exclusive=True)
        if data is None:
            return fail("该日期记录已存在", 40901, 409)
        return success(data, "记录已创建"), 201


class DailyCalendarResource(_DailyResource):
    def get(self):
        month = request.args.get("month")
        if not month:
            return fail("缺少 month 参数")
        if not _valid_date(month + "-01"):
            return fail("month 格式必须为 YYYY-MM")
        return success(store.calendar_marks(month, current_user_id()))


class DailyRecordResource(_DailyResource):
    def patch(self, record_id):
        payload = json_body()
        if not {"note", "summary", "mood"} & payload.keys():
            return fail("缺少每日记录字段")
        if any(not isinstance(payload.get(key, ""), str) for key in ("note", "summary", "mood")):
            return fail("每日记录字段必须是文本")
        if "note" in payload and len(payload["note"]) > 500:
            return fail("每日备注不能超过 500 个字符")
        if "summary" in payload and len(payload["summary"]) > 1000:
            return fail("健康小结不能超过 1000 个字符")
        if "mood" in payload and payload["mood"] not in {
            "平稳",
            "愉快",
            "疲惫",
            "焦虑",
            "不适",
            "",
        }:
            return fail("mood 参数无效")
        data = store.update_daily_record(record_id, payload, current_user_id())
        if data is None:
            return fail("每日记录不存在", 40401, 404)
        return success(data)


class DailyVitalsResource(_DailyResource):
    def patch(self, record_id):
        payload = json_body()
        ranges = {
            "systolic_pressure": (60, 260),
            "diastolic_pressure": (30, 160),
            "fasting_glucose": (1, 40),
            "postprandial_glucose": (1, 40),
            "weight_kg": (20, 300),
        }
        if not ranges.keys() & payload.keys():
            return fail("请至少填写一项体征")
        if not isinstance(payload.get("remark", ""), str) or len(payload.get("remark", "")) > 255:
            return fail("体征备注必须为 255 个字符以内的文本")
        if "measured_at" in payload:
            from datetime import datetime
            from app.services.demo_store import CN_TZ

            try:
                measured = datetime.fromisoformat(payload["measured_at"])
                if measured.tzinfo:
                    measured = measured.astimezone(CN_TZ).replace(tzinfo=None)
            except (TypeError, ValueError, OverflowError):
                return fail("measured_at 格式无效")
            payload["measured_at"] = measured
        for field, (minimum, maximum) in ranges.items():
            if field not in payload:
                continue
            try:
                value = float(payload[field])
            except (TypeError, ValueError, OverflowError):
                return fail(f"{field} 必须是数字")
            if isinstance(payload[field], bool) or not minimum <= value <= maximum:
                return fail(f"{field} 超出合理范围 {minimum}-{maximum}")
            if field.endswith("_pressure") and not value.is_integer():
                return fail("血压必须为整数")
            payload[field] = int(value) if field.endswith("_pressure") else value
        try:
            data = store.update_vitals(record_id, payload, current_user_id())
        except ValueError as exc:
            return fail(str(exc))
        if data is None:
            return fail("每日记录不存在", 40401, 404)
        return success(data)


class DailyTasksResource(_DailyResource):
    def get(self, record_id):
        if not store.get_record_by_id(record_id, current_user_id()):
            return fail("每日记录不存在", 40401, 404)
        return success(store.serialize_tasks(record_id, current_user_id()))


class DailyTaskResource(_DailyResource):
    def patch(self, task_id):
        payload = json_body()
        if "is_done" not in payload:
            return fail("缺少 is_done 参数")
        if not isinstance(payload["is_done"], bool):
            return fail("is_done 必须为布尔值")
        try:
            data = store.update_task(task_id, payload["is_done"], current_user_id())
        except ValueError as exc:
            return fail(str(exc))
        if data is None:
            return fail("待办不存在", 40401, 404)
        return success(data)


class DailyTaskTemplateCurrentResource(_DailyResource):
    def get(self):
        record_date = request.args.get("date", today_str())
        if not _valid_date(record_date):
            return fail("date 格式必须为 YYYY-MM-DD")
        return success(store.get_current_template(record_date, current_user_id()))

    def put(self):
        payload = json_body()
        today = today_str()
        effective_date = payload.get("effective_date")
        items = payload.get("items", [])
        if not _valid_date(effective_date):
            return fail("effective_date 格式必须为 YYYY-MM-DD")
        if effective_date != today:
            return fail("只能修改北京时间今天的待办模板")
        if not isinstance(items, list):
            return fail("items 必须是数组")
        normalized_items = []
        for index, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                return fail(f"第 {index} 项待办格式无效")
            if not isinstance(item.get("task_name"), str) or not item["task_name"].strip():
                return fail(f"第 {index} 项待办名称无效")
            task_name = item["task_name"].strip()
            if len(task_name) > 100:
                return fail(f"第 {index} 项待办名称不能超过 100 个字符")
            try:
                sort_order = int(str(item.get("sort_order", index)))
                if not 0 <= sort_order <= 2147483647:
                    return fail(f"第 {index} 项排序超出范围")
            except (TypeError, ValueError):
                return fail(f"第 {index} 项待办排序必须是数字")
            normalized_items.append(
                {
                    "task_name": task_name,
                    "sort_order": sort_order,
                }
            )
        if not normalized_items:
            return fail("请至少保留一条待办事项")
        try:
            return success(
                store.update_template(effective_date, normalized_items, current_user_id())
            )
        except ValueError:
            return fail("日期已变化，请刷新今日待办")


class DailyTasksGenerateResource(_DailyResource):
    allow_empty_body = True

    def post(self, record_id):
        payload = json_body()
        if "date" in payload and not _valid_date(payload["date"]):
            return fail("date 格式必须为 YYYY-MM-DD")
        try:
            data = store.generate_tasks_for_record(
                record_id, payload.get("date"), current_user_id()
            )
        except ValueError:
            return fail("date 与每日记录日期不一致")
        if data is None:
            return fail("每日记录不存在", 40401, 404)
        return success(data)


class DailyMealsResource(_DailyResource):
    def get(self, record_id):
        user_id = current_user_id()
        if not store.get_record_by_id(record_id, user_id):
            return fail("每日记录不存在", 40401, 404)
        return success(store.get_meals(record_id, user_id))

    def post(self, record_id):
        payload = json_body()
        error = _meal_error(payload)
        if error:
            return fail(error)
        data = store.add_meal(record_id, payload, current_user_id())
        if data is None:
            return fail("每日记录不存在", 40401, 404)
        return success(
            {
                "id": data["id"],
                "meal_type": data["meal_type"],
                "meal_name": data["meal_name"],
            }
        )


class MealResource(_DailyResource):
    def put(self, meal_id):
        payload = json_body()
        error = _meal_error(payload, partial=True)
        if error:
            return fail(error)
        data = store.update_meal(meal_id, payload, current_user_id())
        if data is None:
            return fail("饮食记录不存在", 40401, 404)
        return success(data)

    def delete(self, meal_id):
        deleted = store.delete_meal(meal_id, current_user_id())
        if not deleted:
            return fail("饮食记录不存在", 40401, 404)
        return success(True)


class VitalsTrendResource(Resource):
    def get(self):
        from app.services.forecast import InvalidWindow

        try:
            return success(
                store.trends(
                    request.args.get("range", "7d"),
                    current_user_id(),
                    start_date=request.args.get("start_date"),
                    end_date=request.args.get("end_date"),
                )
            )
        except InvalidWindow as exc:
            return fail(str(exc))


class VitalsPredictionResource(Resource):
    def get(self):
        days = request.args.get("days", "7")
        if not (1 <= len(days) <= 2 and days.isascii() and days.isdigit() and 1 <= int(days) <= 30):
            return fail("days 必须为 1 至 30 的整数")
        return success(store.predictions(int(days), user_id=current_user_id()))


class AlertsResource(_DailyResource):
    def get(self):
        target = request.args.get("date")
        if target is not None and not _valid_date(target):
            return fail("date 格式必须为 YYYY-MM-DD")
        return success(store.list_alerts(target, current_user_id()))


class AlertReadResource(_DailyResource):
    allow_empty_body = True

    def patch(self, alert_id):
        if not store.mark_alert_read(alert_id, current_user_id()):
            return fail("提醒不存在", 40401, 404)
        return success(True)
