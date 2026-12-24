import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.database import get_db
from app.main import app

client = TestClient(app)
ADMIN = {"X-Admin-Key": "test-admin-key"}


def test_lead_is_saved_and_listed_newest_first():
    first = client.post("/api/leads", json={"contact": "  +998901234567  ", "name": "Анна"})
    second = client.post("/api/leads", json={"contact": "@second"})
    assert first.status_code == second.status_code == 200
    leads = client.get("/api/leads", headers=ADMIN).json()
    assert [lead["id"] for lead in leads[:2]] == [second.json()["id"], first.json()["id"]]
    assert leads[1]["contact"] == "+998901234567"
    assert len(client.get("/api/leads?limit=1", headers=ADMIN).json()) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"contact": "   "},
        {"contact": "x" * 256},
        {"contact": "+998901234567", "name": "x" * 256},
        {"contact": "+998901234567", "message": "x" * 5001},
    ],
)
def test_bad_lead_is_rejected(payload):
    assert client.post("/api/leads", json=payload).status_code == 422


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Key": "wrong"}, {"X-Admin-Key": ""}])
def test_leads_need_the_admin_key(headers):
    assert client.get("/api/leads", headers=headers).status_code == 403


def test_leads_stay_closed_without_a_configured_key(monkeypatch):
    monkeypatch.delenv("BACKEND_ADMIN_KEY")
    assert client.get("/api/leads", headers={"X-Admin-Key": ""}).status_code == 403


def test_readiness_follows_the_database():
    assert client.get("/ready").status_code == 200

    class BrokenSession:
        def execute(self, *_):
            raise OperationalError("SELECT 1", {}, Exception("down"))

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    try:
        assert client.get("/ready").status_code == 503
        assert client.get("/health").status_code == 200
    finally:
        app.dependency_overrides.clear()
