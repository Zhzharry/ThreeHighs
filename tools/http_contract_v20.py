"""Exercise every API through loopback HTTP in a disposable test database."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from concurrent.futures import ThreadPoolExecutor
from werkzeug.serving import make_server
import docker_contract as contract


def run():
    if not __debug__:
        raise RuntimeError("Assertions required")
    suite = contract.suite
    with TemporaryDirectory() as tmp:
        fixture = suite.api_client.__wrapped__(Path(tmp))
        app = next(fixture).application
        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            contract.origin = f"http://127.0.0.1:{server.server_port}"
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                api = contract.Client()
                user = suite.user_headers.__wrapped__(api)
                admin = suite.admin_headers.__wrapped__(api)

                def read(_):
                    data = suite.ok(
                        api.get("/api/v1/daily-records/today", headers=user)
                    )
                    return data["record"]["id"], tuple(t["id"] for t in data["tasks"])

                read(0)
                with ThreadPoolExecutor(max_workers=6) as pool:
                    assert len(set(pool.map(read, range(12)))) == 1
                print("PASS 12 concurrent reads after initialization")
                suite.test_every_registered_api_endpoint_and_demo_rag(api, user, admin)
                assert next(fixture, None) is None
            finally:
                server.shutdown()
                worker.join()
                with app.app_context():
                    from app.extensions import db

                    db.session.remove()
                    db.engine.dispose()


if __name__ == "__main__":
    run()
