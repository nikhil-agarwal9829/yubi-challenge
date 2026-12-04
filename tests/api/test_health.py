"""API health, version, and static UI smoke tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from bondsmith.api.app import create_app


def test_health_and_version_endpoints() -> None:
    """Health and version endpoints return HTTP 200 with expected payload."""
    client = TestClient(create_app())

    health_resp = client.get("/api/v1/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    version_resp = client.get("/api/v1/version")
    assert version_resp.status_code == 200
    assert version_resp.json()["service"] == "bondsmith"

    ui_resp = client.get("/")
    assert ui_resp.status_code == 200
    assert "Bondsmith" in ui_resp.text
