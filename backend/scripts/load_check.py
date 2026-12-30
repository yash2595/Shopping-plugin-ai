"""Bounded load/concurrency check — CI me bhaari nahi, haath se chalao.

Asal HTTP raaste (FastAPI TestClient, har worker ka apna client) par
concurrent requests chalata hai: brain route (fake/rules provider,
asli model kabhi nahi), workflow create/list, pending-action polling,
snapshot ingestion. Har scenario ke exact numbers chhapta hai:
requests, success/fail, status counts, latency avg/p95/max (ms).

Suraksha: sirf *_test database par chalega (TEST_DATABASE_URL), apna
user/listing banakar aakhir me saaf kar deta hai. Live server/model/
retailer isse VERIFIED nahi hota — ye local test DB ka proof hai.

Usage (backend/ se):
    TEST_DATABASE_URL=postgresql+psycopg://.../shopping_test \\
        python scripts/load_check.py [--workers 10] [--scale 1]
"""

import argparse
import concurrent.futures
import os
import statistics
import sys
import threading
import time
import uuid
from collections import Counter

os.environ.setdefault("ENV", "test")
os.environ.setdefault("JOB_SECRET", "test-only-job-secret-at-least-32-chars")
os.environ.setdefault("AI_RUNTIME_ENABLED", "true")
for _var in list(os.environ):
    if "proxy" in _var.lower():
        del os.environ[_var]

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def _percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, int(round(pct / 100 * len(ordered))) - 1))
    return ordered[rank]


class Scenario:
    def __init__(self, name):
        self.name = name
        self.statuses = Counter()
        self.latencies_ms = []
        self.errors = []
        self._lock = threading.Lock()

    def record(self, status, latency_ms, error=None):
        with self._lock:
            self.statuses[status] += 1
            self.latencies_ms.append(latency_ms)
            if error:
                self.errors.append(error)

    def report(self):
        total = sum(self.statuses.values())
        ok = sum(n for code, n in self.statuses.items() if 200 <= code < 300)
        avg = statistics.fmean(self.latencies_ms) if self.latencies_ms else 0.0
        print(
            f"{self.name}: requests={total} success={ok} fail={total - ok} "
            f"status={dict(sorted(self.statuses.items()))} "
            f"latency_ms avg={avg:.1f} p95={_percentile(self.latencies_ms, 95):.1f} "
            f"max={max(self.latencies_ms, default=0.0):.1f}"
        )
        for error in self.errors[:3]:
            print(f"  error: {error}")
        return ok, total


def main():
    parser = argparse.ArgumentParser(description="Bounded Vaani load check")
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--scale", type=int, default=1, help="request counts ka guna")
    args = parser.parse_args()
    workers = max(1, min(args.workers, 32))
    scale = max(1, min(args.scale, 10))

    from sqlalchemy import create_engine, delete
    from sqlalchemy.engine.url import make_url
    from sqlalchemy.orm import Session

    from app.config import get_settings

    settings = get_settings()
    db_name = make_url(settings.TEST_DATABASE_URL).database or ""
    if not db_name.endswith("_test"):
        print(f"REFUSED: TEST_DATABASE_URL database '{db_name}' *_test nahi hai.")
        return 2

    # Alembic head tak schema pakka karo (test DB hi hai).
    from alembic.config import Config

    from alembic import command

    os.environ["ALEMBIC_DATABASE_URL"] = settings.TEST_DATABASE_URL
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", settings.TEST_DATABASE_URL)
    command.upgrade(cfg, "head")

    engine = create_engine(
        settings.TEST_DATABASE_URL,
        pool_size=workers + 5,
        max_overflow=workers,
        connect_args={"prepare_threshold": None, "client_encoding": "utf8"},
    )

    from fastapi.testclient import TestClient

    from app.ai.mock import MockProvider
    from app.db import get_db
    from app.deps import get_ai_provider
    from app.main import create_app
    from app.models.product import Listing
    from app.models.user import User
    from app.services.auth_service import AuthService

    app = create_app()

    def override_get_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_ai_provider] = lambda: MockProvider()

    with Session(engine) as db:
        token, _ = AuthService().register_anonymous_user(db)
        user = AuthService().authenticate_token(db, token)
        user_id = user.id
    headers = {"Authorization": f"Bearer {token}"}
    run_tag = uuid.uuid4().hex[:8]

    clients = [TestClient(app) for _ in range(workers)]
    for client in clients:
        client.__enter__()
    def pick_client(index):
        return clients[index % workers]

    def run_scenario(name, count, make_request):
        scenario = Scenario(name)

        def task(index):
            client = pick_client(index)
            started = time.perf_counter()
            try:
                response = make_request(client, index)
                scenario.record(
                    response.status_code,
                    (time.perf_counter() - started) * 1000,
                    None
                    if response.status_code < 400
                    else f"{response.status_code} {response.text[:160]}",
                )
            except Exception as exc:  # noqa: BLE001 - load proof me ginna hai
                scenario.record(
                    0,
                    (time.perf_counter() - started) * 1000,
                    f"{type(exc).__name__}: {exc}"[:160],
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(task, range(count)))
        return scenario.report()

    results = []
    try:
        # 1. Brain route (rules/fake provider; asli model nahi).
        results.append(
            run_scenario(
                "brain_route",
                60 * scale,
                lambda c, i: c.post(
                    "/v1/brain/route",
                    headers=headers,
                    json={"message": "mujhe runner shoes kharidne hain"},
                ),
            )
        )
        # 2. Workflow create.
        results.append(
            run_scenario(
                "workflow_create",
                40 * scale,
                lambda c, i: c.post(
                    "/v1/workflows",
                    headers=headers,
                    json={
                        "goal": f"load check {run_tag} {i}",
                        "skill": "shopping",
                        "intent": "market_search",
                        "understood": "Load check workflow.",
                    },
                ),
            )
        )
        # 3. Workflow list.
        results.append(
            run_scenario(
                "workflow_list",
                60 * scale,
                lambda c, i: c.get(
                    "/v1/workflows", headers=headers, params={"limit": 50}
                ),
            )
        )
        # 4. Pending-action polling: pehle ek flow chalakar pending banao.
        setup = clients[0]
        created = setup.post(
            "/v1/workflows",
            headers=headers,
            json={
                "goal": "runner shoes saste me chahiye",
                "skill": "shopping",
                "intent": "market_search",
                "understood": "Runner shoes compare karke reviews dekhne hain.",
                "steps": [
                    {
                        "step_id": "search",
                        "title": "search",
                        "kind": "tool",
                        "tool": "market_search",
                        "verification": "record me saaf ho",
                        "depends_on": [],
                        "max_retries": 0,
                    },
                    {
                        "step_id": "open",
                        "title": "open",
                        "kind": "tool",
                        "tool": "open_offer",
                        "verification": "record me saaf ho",
                        "depends_on": ["search"],
                        "max_retries": 0,
                    },
                ],
            },
        )
        assert created.status_code == 201, created.text
        workflow_id = created.json()["id"]
        offers = setup.put(
            f"/v1/workflows/{workflow_id}/tool-context",
            headers=headers,
            json={
                "query": "runner shoes",
                "offers": [
                    {
                        "title": "Runner Shoes Blue",
                        "retailer": "amazon",
                        "url": "https://www.amazon.in/runner-blue/dp/B001",
                        "price_inr": "1499.00",
                        "rating": "4.5",
                        "rating_count": 800,
                        "in_stock": True,
                    }
                ],
            },
        )
        assert offers.status_code == 200, offers.text
        ran = setup.post(f"/v1/workflows/{workflow_id}/run", headers=headers)
        assert ran.status_code == 200, ran.text
        results.append(
            run_scenario(
                "pending_poll",
                80 * scale,
                lambda c, i: c.get(
                    f"/v1/workflows/{workflow_id}/pending-actions",
                    headers=headers,
                    params={"only_pending": "true"},
                ),
            )
        )
        # 5. Snapshot ingestion: ek hi naye product par concurrent
        # (listing upsert race yahi pakda jata hai).
        results.append(
            run_scenario(
                "snapshot_ingest_same_product",
                40 * scale,
                lambda c, i: c.post(
                    "/v1/snapshots",
                    headers=headers,
                    json={
                        "retailer": "amazon",
                        "retailer_product_id": f"LOAD{run_tag}",
                        "title": "Load Check Shoes",
                        "url": "https://www.amazon.in/load/dp/B999",
                        "price": "1499.00",
                        "availability": "in_stock",
                    },
                ),
            )
        )
    finally:
        for client in clients:
            client.__exit__(None, None, None)
        with Session(engine) as db:
            db.execute(
                delete(Listing).where(
                    Listing.retailer_product_id == f"LOAD{run_tag}"
                )
            )
            db.execute(delete(User).where(User.id == user_id))
            db.commit()
        engine.dispose()

    total_ok = sum(ok for ok, _ in results)
    total = sum(n for _, n in results)
    print(f"TOTAL: requests={total} success={total_ok} fail={total - total_ok}")
    return 0 if total_ok == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
