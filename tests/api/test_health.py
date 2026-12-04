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
    ver_data = version_resp.json()
    assert ver_data["service"] == "bondsmith"
    assert set(ver_data["backends"]) >= {"scalar", "numpy", "numba"}

    price_resp = client.post(
        "/api/v1/price",
        json={
            "bond": {
                "bond_id": "API_1",
                "issue_date": "2025-01-15",
                "maturity_date": "2030-01-15",
                "coupon_rate": 0.07,
                "frequency": 2,
                "day_count": "30/360_US",
                "business_day_convention": "Unadjusted",
            },
            "settlement_date": "2026-12-04",
            "ytm": 0.075,
            "backend": "numba",
        },
    )
    assert price_resp.status_code == 200
    assert price_resp.json()["backend_used"] == "numba"

    ui_resp = client.get("/")
    assert ui_resp.status_code == 200
    assert "Bondsmith" in ui_resp.text
