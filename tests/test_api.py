"""FastAPI control plane unit tests using TestClient and fake Redis/SQLite."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from crawler_platform.api.main import app, get_redis_client
from crawler_platform.db.models import Base
from crawler_platform.db.session import get_db


class FakeRedis:
    """Minimal in-memory Redis double for FastAPI control plane tests."""

    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.kv: dict[str, str] = {}

    def ping(self) -> bool:
        return True

    def lpush(self, key: str, value: str) -> int:
        self.lists.setdefault(key, []).insert(0, value)
        return len(self.lists[key])

    def rpop(self, key: str) -> str | None:
        items = self.lists.get(key, [])
        return items.pop() if items else None

    def llen(self, key: str) -> int:
        return len(self.lists.get(key, []))

    def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    def delete(self, key: str) -> int:
        self.kv.pop(key, None)
        return 1

    def get(self, key: str) -> str | None:
        return self.kv.get(key)

    def scan_iter(self, match: str = "*") -> Any:
        prefix = match.rstrip("*")
        return [k for k in self.kv if k.startswith(prefix)]


def _build_test_client() -> tuple[TestClient, FakeRedis]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, future=True)
    fake_redis = FakeRedis()

    def override_db() -> Any:
        session: Session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_redis_client] = lambda: fake_redis
    return TestClient(app), fake_redis


def test_healthz_and_metrics() -> None:
    client, _ = _build_test_client()
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    m_resp = client.get("/metrics")
    assert m_resp.status_code == 200
    assert "crawler_active_workers" in m_resp.text


def test_trigger_job_and_cluster_status() -> None:
    client, fake_redis = _build_test_client()

    resp = client.post(
        "/api/v1/jobs/trigger",
        json={"spider": "nashville_watch", "max_pages": 2},
    )
    assert resp.status_code == 200
    assert resp.json()["queued"] is True
    assert fake_redis.llen("cp:nashville_watch:start_urls") == 1

    status_resp = client.get("/api/v1/cluster/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["queues"]["nashville_watch"]["start_urls"] == 1
