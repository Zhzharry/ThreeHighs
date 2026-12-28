from test_reports import client
from app.services.coach import coach


def test_cloud_and_draft(client, monkeypatch):
    url = "/api/v1/ai/conversations"
    cid = client.post(url, json={"title": "测试"}).json["data"]["conversation_id"]
    url += f"/{cid}/messages"

    def ask(text, **kw):
        return client.post(
            url, json=dict(content=text, retrieval_mode="relevant", **kw)
        )

    calls = []

    def fake(q, f, history=()):
        calls.append(q)
        return "根据本次查询结果。", "ok", 18

    monkeypatch.setattr("app.services.coach.cloud", fake)
    assert ask("本周周报").json["data"]["retrieval"]["mode"] == "local_tools"
    assert ask("记录两个鸡蛋", cloud_consent=True).json["data"]["draft"]["foods"]
    assert ask("停药", cloud_consent=True).status_code == 200
    assert ask("本周周报", cloud_consent=1).status_code == 400
    assert calls == ["记录两个鸡蛋", "停药"]
    assert (
        ask("150克米饭热量", cloud_consent=True).json["data"]["provider_status"] == "ok"
    )
    assert calls == ["记录两个鸡蛋", "停药", "150克米饭热量"]


def test_fallback(client):
    client.application.config.update(DEEPSEEK_API_KEY="")
    with client.application.app_context():
        r = coach(1, "150克米饭热量", False, None, True)
        assert "195" in r["content"] and r["mode"] == "local_fallback"


def test_cloud_diagnostics(client, monkeypatch):
    import socket

    path = "/api/v1/ai/conversations"
    client.application.config.update(DEEPSEEK_API_KEY="")
    assert client.get(path).json["data"]["deepseek_configured"] is False
    cid = client.post(path, json={"title": "Synthetic"}).json["data"]["conversation_id"]

    def ask(q="150克米饭热量", consent=True):
        return client.post(
            f"{path}/{cid}/messages",
            json=dict(
                content=q,
                cloud_consent=consent,
                use_daily_context=False,
                retrieval_mode="relevant",
            ),
        ).json["data"]

    assert ask()["provider_status"] == "not_configured"
    client.application.config.update(DEEPSEEK_API_KEY="test-placeholder")
    assert client.get(path).json["data"]["deepseek_configured"] is True

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            raise socket.gaierror(11001, "resolution failed")

        def close(self):
            pass

    monkeypatch.setattr("app.services.coach.HTTPSConnection", Connection)
    assert "provider_status" not in ask(consent=False)
    assert ask("记录两个鸡蛋")["provider_status"] == "dns_error"
    assert ask("停药")["provider_status"] == "dns_error"
    assert ask("xyzzyyy")["provider_status"] == "dns_error"
    result = ask()
    assert result["provider_status"] == "dns_error"
    assert "total_tokens" not in result
    assert "195" in result["assistant_message"]["content"]
    assert "test-placeholder" not in str(result)

    class Response:
        status = 200

        def read(self, size):
            return b'{"usage":{"total_tokens":54},"choices":[{"message":{"content":"195"},"finish_reason":"stop"}]}'

    monkeypatch.setattr(Connection, "request", lambda *a, **kw: None)
    monkeypatch.setattr(
        Connection, "getresponse", lambda self: Response(), raising=False
    )
    result = ask()
    assert result["provider_status"] == "ok" and result["total_tokens"] == 54
    assert "Tokens" not in result["assistant_message"]["content"]
    for code in (401, 402, 429, 503):
        Response.status = code
        assert ask()["provider_status"] == f"http_{code}"


def test_session_context_and_privacy(client, monkeypatch):
    from test_reports import auth
    from app.repositories import AiRepository

    path = "/api/v1/ai/conversations"
    cid, other = [client.post(path, json={}).json["data"]["conversation_id"] for _ in range(2)]
    calls = []

    def fake(q, facts, history=()):
        calls.append((q, facts, history))
        return "可以说说具体情况吗？", "ok", 66

    monkeypatch.setattr("app.services.coach.cloud", fake)

    def send(text, ids=None, personal=True, cloud=True, target=cid):
        return client.post(f"{path}/{target}/messages", json=dict(
            content=text, retrieval_mode="relevant", cloud_consent=cloud,
            use_daily_context=personal, context_ids=[] if ids is None else ids,
        ))

    for ids in ([True], [0], [1, 2, 3, 4], ["1"], "abc", [{}]):
        assert send("你好", ids).status_code == 400
    assert send("你好", [1], cloud=False).status_code == 400
    for q, expected in [("我会生病嘛？", "担心"), ("今天血压是多少", "每日记录")]:
        msg = send(q, cloud=False).json["data"]["assistant_message"]
        assert expected in msg["content"]
    assert "开启" in send("今天血压是多少", personal=False, cloud=False).json["data"]["assistant_message"]["content"]
    assert not calls
    ids = []
    for q in ("我会生病嘛？", "今天血压是多少", "那昨天呢？", "你好", "在吗"):
        data = send(q, ids[-3:]).json["data"]
        assert data["retrieval"]["mode"] == "deepseek"
        assert data["total_tokens"] == 66 and "Tokens" not in data["assistant_message"]["content"]
        assert len(calls[-1][2]) == min(len(ids), 3)
        ids.append(data["assistant_message"]["id"])
    assert calls[1][0] == "今天血压是多少" and calls[2][0] == "那昨天呢？"
    for _, context, _ in calls[1:3]:
        assert context["本地搜索结果"] == [] and context["查询类型"] == "个人记录"
    assert calls[2][2][0]["问题"] == "我会生病嘛？"
    assert calls[-1][2][0]["问题"] == "今天血压是多少"
    send("另一会话", ids[-3:], target=other)
    assert not calls[-1][2]
    send("关闭个人记录", ids[-3:], personal=False)
    assert not calls[-1][2]
    with client.application.app_context():
        AiRepository.add_message(cid, "assistant", "DeepSeek 解读 · 本次 54 Tokens · 仅供核对\n旧回答")
    assert "Tokens" not in client.get(f"{path}/{cid}/messages").get_data(as_text=True)
    preview = next(r for r in client.get(path).json["data"]["items"] if r["id"] == cid)
    assert "旧回答" in preview["last_message"] and "Tokens" not in preview["last_message"]
    client.environ_base["HTTP_AUTHORIZATION"] = auth(2)
    count = len(calls)
    assert send("其他用户", ids[-3:]).status_code == 404
    assert len(calls) == count


def test_follow_up_reads_the_right_day(client, monkeypatch):
    from datetime import date, timedelta
    from app.models import HealthReading
    from app.extensions import db
    from app.services.demo_store import today_str

    today = date.fromisoformat(today_str())
    with client.application.app_context():
        for owner, offset, high, low in [(1, 0, 127, 78), (1, 1, 118, 72), (2, 1, 159, 92)]:
            db.session.add(HealthReading(
                user_id=owner, reading_date=today - timedelta(days=offset),
                context="morning", reading_time="07:30",
                systolic_pressure=high, diastolic_pressure=low,
            ))
        db.session.commit()
    path = "/api/v1/ai/conversations"
    cid = client.post(path, json={"title":"血压追问"}).json["data"]["conversation_id"]
    messages = f"{path}/{cid}/messages"
    summaries = []

    def fake(q, facts, history=()):
        summaries.append(facts["本地搜索结果"][0]["内容"])
        return "请查看测量记录。", "ok", 12

    monkeypatch.setattr("app.services.coach.cloud", fake)
    ids = []
    for q in ("今天血压是多少", "那昨天呢？"):
        response = client.post(messages, json=dict(content=q, retrieval_mode="relevant",
                               use_daily_context=True, cloud_consent=True, context_ids=ids))
        data = response.json["data"]
        assert data["retrieval"]["hit_count"] == 1
        ids.append(data["assistant_message"]["id"])
    assert "127 mmHg" in summaries[0] and "78 mmHg" in summaries[0]
    assert "118 mmHg" in summaries[1] and "72 mmHg" in summaries[1]
    assert "127 mmHg" not in summaries[1] and "159 mmHg" not in summaries[1]


def test_rice_question_routes_to_cloud_with_catalogue(client, monkeypatch):
    calls = []

    def fake(q, facts, history=()):
        calls.append((q, facts))
        return "按每100 g计算，热量约130 kcal。", "ok", 25

    monkeypatch.setattr("app.services.coach.cloud", fake)
    path = "/api/v1/ai/conversations"
    cid = client.post(path, json={}).json["data"]["conversation_id"]
    for cloud in (False, True):
        for q in ("米饭的热量是多杀呢", "米饭的热量是多少呢"):
            data = client.post(f"{path}/{cid}/messages", json=dict(
                content=q, retrieval_mode="relevant", use_daily_context=True, cloud_consent=cloud
            )).json["data"]
            assert data["retrieval"]["mode"] == ("deepseek" if cloud else "local_ranked")
            assert data["retrieval"]["items"][0]["source"] == "nutrition_catalogue"
            assert "130" in data["assistant_message"]["content"]
            assert "no_evidence" not in data["assistant_message"]["content"]
    assert len(calls) == 2
    for _, context in calls:
        facts = context["本地搜索结果"][0]
        assert facts["来源"] == "nutrition_catalogue"
        assert "每100 g" in facts["内容"] and "130" in facts["内容"]
