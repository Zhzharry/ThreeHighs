"""Run only on the disposable local stack created by verify-docker.ps1."""
import sys
import os
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
import requests

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "backend" / part) for part in ("", "integration_tests", "tests")]
import test_all_api_contracts as suite

origin = "http://127.0.0.1:25000"
consent = dict(privacy_policy_accepted=True, user_agreement_accepted=True, health_data_consent=True)


class Client:
    def __getattr__(self, method):
        def submit(path, **kwargs):
            assert path.startswith("/api/v1/")
            kwargs.pop("content_type", None)
            fields = kwargs.get("data", {}).copy()
            for key, value in fields.items():
                if isinstance(value, tuple):
                    file, name = kwargs["data"].pop(key)
                    kwargs.setdefault("files", {})[key] = (name, file)
            with requests.Session() as session:
                session.trust_env = False
                response = session.request(method, origin + path, timeout=120, allow_redirects=False, **kwargs)
            print(method.upper(), urlsplit(path).path, response.status_code, flush=True)
            response.data=response.content
            response.mimetype=response.headers.get("Content-Type","").split(";")[0]
            response.get_json = response.json
            return response
        return submit


def main():
    if not re.fullmatch("threehighs-check-[0-9a-f]{12}", os.getenv("CONTRACT_STACK", "")) or not __debug__:
        raise SystemExit("Use tools/verify-docker.ps1 with assertions enabled")
    api = Client()
    response = api.options("/api/v1/daily-records/today", headers={
        "Origin": "http://127.0.0.1:28088", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization"})
    assert response.headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:28088"
    user = suite.user_headers.__wrapped__(api)
    admin = suite.admin_headers.__wrapped__(api)
    suite.ok(api.put("/api/v1/me/consents", headers=user, json=consent))

    def fetch(_):
        today = suite.ok(api.get("/api/v1/daily-records/today", headers=user))
        return today["record"]["id"], tuple(t["id"] for t in today["tasks"])

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert len(set(pool.map(fetch, range(12)))) == 1
    # Render a synthetic specimen locally. Nothing is read from the user's uploads.
    from test_reports import png
    from io import BytesIO
    uploaded = suite.ok(api.post("/api/v1/reports/upload", headers=user,
                                data={"file": (BytesIO(png("GLU 7.32 mmol/L")), "generated.png")}))
    path = "/api/v1/reports/" + str(uploaded["report_id"])
    result = suite.ok(api.post(path + "/recognize", headers=user))
    assert result["status"] == "review_pending", result
    items = suite.ok(api.get(path + "/indicators", headers=user))
    assert items[0]["value"] == "7.32" and items[0]["status"] == "unknown", items
    suite.ok(api.delete(path, headers=user))
    print("PASS Linux RapidOCR synthetic GLU 7.32 with no reference marked unknown")
    suite.test_every_registered_api_endpoint_and_demo_rag(api, user, admin)
    assert api.get("/api/v1/daily-records/today", headers=user).status_code in (401,403)
    suite.ok(api.post("/api/v1/auth/logout", headers=admin))
    assert api.get("/api/v1/admin/dashboard", headers=admin).status_code == 401
    print("PASS MySQL HTTP contract, CORS, 12 concurrent reads and logout")


if __name__ == "__main__":
    main()
