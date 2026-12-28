"""Opt-in paid smoke test, only disposable accounts and synthetic data."""

import os, sys, tempfile
import json
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "backend"), str(root / "backend/tests")]
from test_reports import client


def run(report):
    if not __debug__:
        raise SystemExit("Requires assertions enabled")
    if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
        raise SystemExit(
            "未检测到 DEEPSEEK_API_KEY，请在系统环境变量中配置后重新启动。"
        )
    with tempfile.TemporaryDirectory() as tmp:
        c = client.__wrapped__(Path(tmp))
        url = "/api/v1/ai/conversations"
        key = c.post(url, json={"title": "Synthetic test"}).json["data"][
            "conversation_id"
        ]
        total = 0
        for text in ("150克米饭热量", "我想知道150克米饭的热量"):
            r = c.post(
                url + f"/{key}/messages",
                json=dict(
                    retrieval_mode="relevant",
                    cloud_consent=True,
                    content=text,
                    use_daily_context=False,
                ),
            ).json["data"]
            print(
                "DeepSeek",
                r.get("provider_status"),
                r["retrieval"]["mode"],
                "total_tokens",
                r.get("total_tokens", "未返回"),
            )
            count = r.get("total_tokens")
            report["requests"].append(
                {
                    "provider_status": r.get("provider_status"),
                    "mode": r["retrieval"]["mode"],
                    "total_tokens": count
                    if type(count) is int and count >= 0
                    else None,
                }
            )
            if type(count) is int and count > 0:
                total += count
                report["confirmed_tokens"] = total
                print(f"本轮已确认用量合计 {total} Tokens")
            if r.get("provider_status") != "ok":
                raise SystemExit(r["assistant_message"]["content"].splitlines()[0])
            if type(count) is not int or count <= 0:
                raise SystemExit("未收到有效的 DeepSeek 用量。")
            if r["retrieval"]["mode"] != "deepseek":
                raise SystemExit("未使用云端答复。")
            generated = r["assistant_message"]["content"]
            if "195" not in generated:
                raise SystemExit("已收到云端用量，模型正文未包含 195，请检查回答。")
        print("两次在线问答均已收到 DeepSeek 返回的实际用量。")


def main():
    report = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "requests": [],
        "confirmed_tokens": None,
        "passed": False,
    }
    try:
        run(report)
        report["passed"] = True
    finally:
        try:
            directory = root / "tmp"
            directory.mkdir(exist_ok=True)
            path = directory / "deepseek-check.json"
            with tempfile.NamedTemporaryFile(
                mode="w", dir=directory, encoding="utf8", delete=False
            ) as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
            os.replace(f.name, path)
            print("检测结果已保存到 tmp/deepseek-check.json")
        except OSError:
            print("检测结果写入失败，请保留终端输出。")


if __name__ == "__main__":
    main()
