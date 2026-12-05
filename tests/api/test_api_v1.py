"""Comprehensive TestClient tests for every Bondsmith /api/v1 endpoint & RFC 7807 errors."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from bondsmith.api.app import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _sample_bond() -> dict[str, object]:
    return {
        "bond_id": "IN_GOI_2033",
        "issue_date": "2023-02-06",
        "maturity_date": "2033-02-06",
        "coupon_rate": 0.0726,
        "frequency": 2,
        "day_count": "30/360_US",
        "business_day_convention": "Following",
        "calendar": "IN_NSE",
        "settlement_days": 1,
        "record_date_days": 1,
        "preset": "IN_GSEC",
    }


def test_system_presets_and_conventions_endpoints(client: TestClient) -> None:
    """GET /health, /version, /presets, /conventions return 200 with registry metadata."""
    h = client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    v = client.get("/api/v1/version")
    assert v.status_code == 200
    v_data = v.json()
    assert v_data["service"] == "bondsmith"
    assert set(v_data["backends"]) >= {"scalar", "numpy", "numba"}

    p = client.get("/api/v1/presets")
    assert p.status_code == 200
    p_names = {item["name"] for item in p.json()["presets"]}
    assert {"IN_GSEC", "IN_TBILL", "IN_CORP_SEBI", "US_TSY", "EUROBOND"} <= p_names
    samples = p.json()["samples"]
    assert len(samples) >= 3
    for sample in samples:
        pr_s = client.post(
            "/api/v1/price",
            json={
                "bond": sample["bond"],
                "settlement_date": sample["settlement_date"],
                "ytm": sample["ytm"],
            },
        )
        assert pr_s.status_code == 200, f"Sample {sample['label']} failed /price: {pr_s.text}"

    c = client.get("/api/v1/conventions")
    assert c.status_code == 200
    c_data = c.json()
    assert "30/360_US" in c_data["day_counts"]
    assert "IN_NSE" in c_data["calendars"]
    assert "monotone_convex" in c_data["interpolations"]


def test_price_yield_risk_and_cashflows_endpoints(client: TestClient) -> None:
    """POST /price, /yield, /risk, and /cashflows agree mathematically across paths."""
    bond = _sample_bond()
    settle = "2026-12-04"

    pr = client.post(
        "/api/v1/price",
        json={"bond": bond, "settlement_date": settle, "ytm": 0.0715, "backend": "scalar"},
    )
    assert pr.status_code == 200
    pdata = pr.json()
    assert len(pdata["cashflows"]) >= 12
    assert len(pdata["price_yield_curve"]) >= 10
    clean = pdata["clean_price"]

    # Round-trip /yield solver from solved clean price
    yr = client.post(
        "/api/v1/yield",
        json={"bond": bond, "settlement_date": settle, "clean_price": clean},
    )
    assert yr.status_code == 200
    ydata = yr.json()
    assert abs(ydata["ytm"] - 0.0715) < 1e-10
    assert ydata["iterations"] >= 1

    # /yield via numba backend also works
    yr_nb = client.post(
        "/api/v1/yield",
        json={"bond": bond, "settlement_date": settle, "clean_price": clean, "backend": "numba"},
    )
    assert yr_nb.status_code == 200
    assert abs(yr_nb.json()["ytm"] - 0.0715) < 1e-10

    # /risk endpoint
    rr = client.post(
        "/api/v1/risk",
        json={"bond": bond, "settlement_date": settle, "ytm": 0.0715},
    )
    assert rr.status_code == 200
    rdata = rr.json()
    assert rdata["modified_duration"] == pytest.approx(pdata["modified_duration"], rel=1e-12)
    assert rdata["dv01"] > 0.0

    # /cashflows endpoint
    cfr = client.post(
        "/api/v1/cashflows",
        json={"bond": bond, "settlement_date": settle, "ytm": 0.0715},
    )
    assert cfr.status_code == 200
    cfdata = cfr.json()
    assert cfdata["count"] == len(cfdata["cashflows"])
    assert any(flow["pv"] is not None for flow in cfdata["cashflows"])


def test_curve_zspread_scenario_and_demand_endpoints(client: TestClient) -> None:
    """POST /curve/bootstrap, /zspread, /scenario, and /demand execute cleanly."""
    cr = client.post(
        "/api/v1/curve/bootstrap",
        json={"simulate": True, "interpolation": "monotone_convex", "fit_nss": True},
    )
    assert cr.status_code == 200
    cdata = cr.json()
    assert len(cdata["grid"]) >= 8
    assert cdata["nss"] is not None

    bond = _sample_bond()
    # Price off simulated curve inside /price
    pr_c = client.post(
        "/api/v1/price",
        json={
            "bond": bond,
            "settlement_date": "2026-12-04",
            "curve_points": cdata["curve"]["points"],
            "spread_bps": 45.0,
        },
    )
    assert pr_c.status_code == 200
    assert pr_c.json()["z_spread_bps"] == pytest.approx(45.0)

    # /zspread round-trips 45.0 bps spread from the curve price
    zr = client.post(
        "/api/v1/zspread",
        json={
            "bond": bond,
            "settlement_date": "2026-12-04",
            "clean_price": pr_c.json()["clean_price"],
            "curve_points": cdata["curve"]["points"],
        },
    )
    assert zr.status_code == 200
    assert zr.json()["z_spread_bps"] == pytest.approx(45.0, abs=1e-6)

    # /scenario
    sr = client.post(
        "/api/v1/scenario",
        json={"use_sample": True, "shock": "+100bp", "settlement_date": "2026-12-04"},
    )
    assert sr.status_code == 200
    sdata = sr.json()
    assert sdata["pnl_full_reval"] < 0.0
    assert len(sdata["bond_impacts"]) >= 5

    # /demand
    dr = client.post(
        "/api/v1/demand",
        json={"simulate": True, "issue_size": 1500.0, "mode": "uniform"},
    )
    assert dr.status_code == 200
    ddata = dr.json()
    assert ddata["clearing_price"] is not None
    assert ddata["clearing_yield"] is not None
    assert ddata["point_elasticity"] < 0.0


def test_batch_preview_and_rfc7807_error_limits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multipart /ingest/preview & /batch report mapping/quarantine, and enforce limits cleanly."""
    messy_csv = (
        b"Security ID,Issue Dt,Maturity Dt,Cpn %,Freq,Basis,desk_owner\n"
        b"BOND_A,2023-02-06,2033-02-06,7.26%,Semi-Annual,30/360_US,RatesDesk\n"
        b"BAD_BOND,2033-02-06,2023-02-06,7.26%,2,30/360_US,RatesDesk\n"
    )

    prev = client.post(
        "/api/v1/ingest/preview",
        files={"file": ("messy.csv", messy_csv, "text/csv")},
    )
    assert prev.status_code == 200
    prep = prev.json()["report"]
    assert prep["rows_read"] == 2
    assert prep["rows_accepted"] == 1
    assert prep["rows_quarantined"] == 1
    assert "desk_owner" in prep["ignored_fields"]

    batch = client.post(
        "/api/v1/batch",
        files={"file": ("messy.csv", messy_csv, "text/csv")},
        data={"default_yield": "7.15", "backend": "numba"},
    )
    assert batch.status_code == 200
    bdata = batch.json()
    assert bdata["bonds_priced"] == 1
    assert len(bdata["output_sha256"]) == 64
    assert bdata["throughput_bps"] > 0.0

    # RFC 7807 problem+json validation error
    bad_req = client.post(
        "/api/v1/price",
        json={"bond": {"bond_id": ""}, "settlement_date": "not-a-date"},
    )
    assert bad_req.status_code == 422
    assert bad_req.headers["content-type"].startswith("application/problem+json")
    assert "errors" in bad_req.json()

    # Upload byte limit -> 413 application/problem+json
    monkeypatch.setenv("BONDSMITH_MAX_UPLOAD_BYTES", "20")
    too_big = client.post(
        "/api/v1/batch",
        files={"file": ("messy.csv", messy_csv, "text/csv")},
    )
    assert too_big.status_code == 413
    assert too_big.headers["content-type"].startswith("application/problem+json")

    # Row limit -> 422 application/problem+json
    monkeypatch.setenv("BONDSMITH_MAX_UPLOAD_BYTES", "1000000")
    monkeypatch.setenv("BONDSMITH_MAX_BATCH_ROWS", "1")
    too_many = client.post(
        "/api/v1/batch",
        files={"file": ("messy.csv", messy_csv, "text/csv")},
    )
    assert too_many.status_code == 422
    assert too_many.headers["content-type"].startswith("application/problem+json")
