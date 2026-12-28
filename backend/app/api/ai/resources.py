from flask import current_app, request
from flask_restful import Resource

from app.api.common.responses import fail, json_body, pagination_args, success
from app.api.common.identity import current_user_id
from app.services.demo_store import today_str, store


def _valid_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _payload():
    payload = json_body()
    if not isinstance(payload, dict) or (not payload and request.get_json(silent=True) != {}):
        return None
    related_date = payload.get("related_date")
    if related_date is not None and not store.valid_ai_date(related_date):
        return None
    return payload


class AiQuickQuestionsResource(Resource):
    def get(self):
        return success(store.quick_questions())


class AiContextTodayResource(Resource):
    def get(self):
        record_date = request.args.get("date", today_str())
        if not store.valid_ai_date(record_date):
            return fail("date 必须是有效日期，格式为 YYYY-MM-DD")
        return success(store.ai_context_today(record_date, current_user_id()))


class AiConversationsResource(Resource):
    def get(self):
        for field, limit in (("page", 2**31 - 1), ("page_size", 100)):
            if field in request.args and not 1 <= request.args.get(field, 0, type=int) <= limit:
                return fail(f"{field} 必须是 1 到 {limit} 之间的整数")
        page, page_size = pagination_args()
        result = store.list_conversations(page, page_size, current_user_id())
        return success({**result, "deepseek_configured": bool(current_app.config.get("DEEPSEEK_API_KEY", "").strip())})

    def post(self):
        payload = _payload()
        if payload is None:
            return fail("请提交 JSON 对象，related_date 应为有效的 YYYY-MM-DD 日期")
        for field, limit in (("title", 100), ("source", 30)):
            if payload.get(field) is not None and not _valid_text(payload[field], limit):
                return fail(f"{field} 必须是 1 到 {limit} 个字符的非空字符串")
        return success(
            store.create_conversation(
                payload.get("title", "健康问答"),
                payload.get("source"),
                payload.get("related_date"),
                current_user_id(),
            )
        )


class AiConversationMessagesResource(Resource):
    def get(self, conversation_id):
        if not 0 < conversation_id < 2**63:
            return fail("会话不存在", 40401, 404)
        data = store.list_messages(conversation_id, current_user_id())
        if data is None:
            return fail("会话不存在", 40401, 404)
        return success(data)

    def post(self, conversation_id):
        if not 0 < conversation_id < 2**63:
            return fail("会话不存在", 40401, 404)
        payload = _payload()
        if payload is None:
            return fail("请提交 JSON 对象，related_date 应为有效的 YYYY-MM-DD 日期")
        content = payload.get("content")
        if not _valid_text(content, 2000):
            return fail("content 必须是 1 到 2000 个字符的非空字符串")
        if not isinstance(payload.get("use_daily_context", True), bool):
            return fail("use_daily_context 必须是布尔值")
        mode = payload.get("retrieval_mode", "legacy")
        if mode not in ("legacy", "relevant"):
            return fail("retrieval_mode 仅支持 relevant 或 legacy")
        consent = payload.get("cloud_consent", False)
        if type(consent) is not bool:
            return fail("云端授权必须为布尔值")
        if consent:
            # Legacy random excerpts must never be forwarded to the model.
            mode = "relevant"
        ids = payload.get("context_ids", [])
        if (not isinstance(ids, list) or len(ids) > 3
                or any(type(n) is not int or not 0 < n < 2**63 for n in ids)
                or (ids and not consent)):
            return fail("context_ids 仅供已授权的智能对话使用，最多提供三个回复 ID")
        data = store.send_message(
            context_ids=ids,
            cloud_consent=consent,
            retrieval_mode=mode,
            conversation_id=conversation_id,
            content=content,
            use_daily_context=payload.get("use_daily_context", not consent),
            related_date=payload.get("related_date"),
            user_id=current_user_id(),
        )
        if data is None:
            return fail("会话不存在", 40401, 404)
        return success(data)


class AiConversationResource(Resource):
    def delete(self, conversation_id):
        if not 0 < conversation_id < 2**63:
            return fail("会话不存在", 40401, 404)
        if not store.delete_conversation(conversation_id, current_user_id()):
            return fail("会话不存在", 40401, 404)
        return success(True)
