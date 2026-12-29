"""Inspect the actual outbound JSON using a capture-only HTTPS transport."""

import json
import pytest

from test_reports import client, auth


@pytest.fixture
def transport(client, monkeypatch):
    from app.services import coach

    class Capture:
        sent = []
        status = 200
        reply = "这是模型的直接回复。"

        def __init__(self, host, timeout):
            assert host == "api.deepseek.com"

        def request(self, method, path, body, headers):
            assert (method, path) == ("POST", "/chat/completions")
            messages = json.loads(body)["messages"]
            assert [m["role"] for m in messages] == ["system", "user"]
            self.sent.append(json.loads(messages[1]["content"]))

        def getresponse(self):
            return self

        def read(self, size):
            return json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": self.reply}}],
                               "usage": {"total_tokens": 42}}).encode()

        def close(self):
            pass

    monkeypatch.setattr(coach, "HTTPSConnection", Capture)
    client.application.config.update(DEEPSEEK_API_KEY="test-only")
    return Capture


@pytest.fixture
def url(client):
    path = "/api/v1/ai/conversations"
    cid = client.post(path, json={}).json["data"]["conversation_id"]
    return f"{path}/{cid}/messages"


@pytest.mark.parametrize("question,count", [
    ("米饭的热量是多少呢", 1),
    ("你好，聊聊周末吧", 0),
    ("我今天血压是多少", 0),
    ("2026-02-31我的血糖是多少", 0),
    ("记录两个鸡蛋", 1),
    ("我能停药吗", 0),
])
def test_every_authorized_question(client, transport, url, question, count):
    data = client.post(url, json={"content": question, "cloud_consent": True,
                                  "use_daily_context": True, "retrieval_mode": "relevant"}).json["data"]
    assert len(transport.sent) == 1
    prompt = transport.sent[0]
    assert prompt["问题"] == question
    assert prompt["允许使用个人记录"] is True
    assert len(prompt["本地搜索结果"]) == count
    for item in prompt["本地搜索结果"]:
        assert set(item) == {"来源", "内容"}
    if count == 0:
        assert "没有找到匹配" not in str(prompt)
    if "鸡蛋" in question:
        assert data["draft"]["foods"] and prompt["餐食草稿待确认"]
    assert data["provider_status"] == "ok"
    assert data["retrieval"]["mode"] == "deepseek"
    message = data["assistant_message"]
    assert message["content"] == transport.reply
    assert bool(message["evidence"]) == bool(count)
    assert client.get(url).json["data"][-1] == message


@pytest.mark.parametrize("options", [{}, {"retrieval_mode": "legacy"}])
def test_cloud_overrides_random_legacy_and_defaults_private_off(client, transport, url, options):
    transport.reply = "这里有 3 个例子。"
    data = client.post(url, json=dict(options, content="能举几个例子吗", cloud_consent=True)).json["data"]
    assert data["assistant_message"]["content"] == transport.reply
    assert transport.sent == [{"问题":"能举几个例子吗", "允许使用个人记录":False,
                               "本地搜索结果":[], "检索状态":"无结果"}]


def test_failures_in_local_reads_do_not_block_delivery(client, transport, url, monkeypatch):
    from app.repositories import AiRepository
    from app.services import coach

    def unavailable(*args, **kwargs):
        raise RuntimeError("exception must stay private")

    monkeypatch.setattr(coach, "query", unavailable)
    monkeypatch.setattr(AiRepository, "recent_context", unavailable)
    data = client.post(url, json=dict(content="原样提问？", cloud_consent=True, context_ids=[9])).json["data"]
    assert transport.sent == [{"问题":"原样提问？", "允许使用个人记录":False,
                               "本地搜索结果":[], "检索状态":"检索失败"}]
    assert data["assistant_message"]["content"] == transport.reply
    assert client.get(url).json["data"][-1] == data["assistant_message"]


def test_no_external_request_without_authorization(client, transport, url):
    assert client.post(url, json={"content":"你好", "retrieval_mode":"relevant"}).status_code == 400
    for mode in ("legacy", "relevant"):
        assert client.post(url, json=dict(content="你好", cloud_consent=False, retrieval_mode=mode)).status_code == 400
    assert client.get(url).json["data"] == []
    assert client.post(url, json={"content":"你好", "cloud_consent":"true"}).status_code == 400
    assert client.post(url, json={"content":"你好", "cloud_consent":True},
                       headers={"Authorization":auth(2)}).status_code == 404
    assert not transport.sent


def test_model_cannot_invent_missing_measurement(client, transport, url):
    transport.reply = "你的血压是 129/83。"
    data = client.post(url, json=dict(content="我今天血压是多少", cloud_consent=True,
                                      use_daily_context=True)).json["data"]
    assert len(transport.sent) == 1
    assert data["provider_status"] == "unverified_number"
    assert "assistant_message" not in data
    assert client.get(url).json["data"] == []
