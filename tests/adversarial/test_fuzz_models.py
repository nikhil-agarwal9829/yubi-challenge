"""Adversarial & Hypothesis fuzzing tests for canonical models, solvers, and ingestion."""

from __future__ import annotations

import math
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError as PydanticValidationError

from bondsmith.domain import Bid, CurvePoint, Quote, TermSheet
from bondsmith.domain.errors import BondsmithError, ConventionError, ConvergenceError
from bondsmith.ingest import ingest_file
from bondsmith.pricing import price_bond, solve_ytm


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"maturity_date": date(2024, 1, 1), "issue_date": date(2025, 1, 1)},
        {"maturity_date": date(2025, 1, 1), "issue_date": date(2025, 1, 1)},
        {"coupon_rate": -0.01},
        {"coupon_rate": 0.75},
        {"coupon_rate": float("nan")},
        {"coupon_rate": float("inf")},
        {"face_value": 0.0},
        {"face_value": -100.0},
        {"frequency": 0, "coupon_type": "fixed"},
        {"frequency": 3, "coupon_type": "fixed"},
        {"ex_coupon_days": -1},
        {"dated_date": date(2025, 12, 1), "issue_date": date(2026, 1, 1)},
        {
            "first_coupon_date": date(2024, 1, 1),
            "issue_date": date(2025, 1, 1),
            "maturity_date": date(2030, 1, 1),
        },
        {
            "penultimate_coupon_date": date(2031, 1, 1),
            "issue_date": date(2025, 1, 1),
            "maturity_date": date(2030, 1, 1),
        },
    ],
)
def test_malformed_termsheet_raises_typed_validation_error(bad_kwargs: dict[str, object]) -> None:
    """Invalid TermSheet fields always raise PydanticValidationError."""
    base: dict[str, object] = {
        "bond_id": "ADV_1",
        "issue_date": date(2025, 1, 1),
        "maturity_date": date(2030, 1, 1),
        "coupon_rate": 0.07,
        "frequency": 2,
    }
    base.update(bad_kwargs)
    with pytest.raises((PydanticValidationError, ValueError)):
        TermSheet.model_validate(base)


@pytest.mark.parametrize(
    "bad_conv",
    [
        {"day_count": "UNKNOWN/365"},
        {"business_day_convention": "RandomBDC"},
        {"calendar": "MARS_HOLIDAYS"},
    ],
)
def test_unknown_conventions_raise_typed_error_on_pricing(bad_conv: dict[str, str]) -> None:
    """Unknown convention names on TermSheet raise ConventionError when pricing."""
    base: dict[str, object] = {
        "bond_id": "ADV_CONV",
        "issue_date": date(2025, 1, 1),
        "maturity_date": date(2030, 1, 1),
        "coupon_rate": 0.07,
        "frequency": 2,
    }
    base.update(bad_conv)
    bond = TermSheet.model_validate(base)
    with pytest.raises(ConventionError):
        price_bond(bond, date(2026, 1, 1), ytm=0.07)


@given(
    bad_val=st.one_of(
        st.just(float("nan")),
        st.just(float("inf")),
        st.just(float("-inf")),
        st.floats(max_value=-0.01, allow_nan=False, allow_infinity=False),
        st.none(),
        st.text(max_size=12),
    ),
    qty=st.one_of(
        st.just(float("nan")),
        st.just(float("inf")),
        st.floats(max_value=0.0, allow_nan=False, allow_infinity=False),
    ),
)
def test_hypothesis_fuzz_bid_and_quote_rejection(bad_val: object, qty: float) -> None:
    """Fuzzing Bid and Quote with NaN/inf/non-positive/wrong types never passes silently."""
    with pytest.raises((PydanticValidationError, ValueError, TypeError)):
        Bid.model_validate({"investor_id": "INV", "bid_price": bad_val, "quantity": qty})

    with pytest.raises((PydanticValidationError, ValueError, TypeError)):
        Quote.model_validate(
            {"bond_id": "B1", "settlement_date": "2026-12-04", "clean_price": bad_val}
        )


def test_curvepoint_and_bid_edge_validators() -> None:
    """CurvePoint requires >=1 quoted metric and rejects NaN/out-of-range DF."""
    with pytest.raises((PydanticValidationError, ValueError)):
        CurvePoint(as_of_date=date(2026, 12, 4), tenor_years=5.0)
    with pytest.raises((PydanticValidationError, ValueError)):
        CurvePoint(as_of_date=date(2026, 12, 4), tenor_years=5.0, discount_factor=float("nan"))
    with pytest.raises((PydanticValidationError, ValueError)):
        Bid(investor_id="INV", quantity=100.0)


@given(
    raw=st.binary(min_size=0, max_size=256),
    ext=st.sampled_from([".csv", ".tsv", ".json", ".jsonl", ".yaml"]),
)
def test_hypothesis_fuzz_raw_corrupt_files_never_crash_untyped(
    tmp_path_factory: pytest.TempPathFactory,
    raw: bytes,
    ext: str,
) -> None:
    """Corrupt/random bytes in any supported format return safely or raise BondsmithError."""
    tmp = tmp_path_factory.mktemp("fuzz")
    fpath = tmp / f"corrupt{ext}"
    fpath.write_bytes(raw)
    try:
        bundle = ingest_file(fpath)
    except BondsmithError:
        return

    for ts in bundle.term_sheets:
        assert math.isfinite(ts.face_value)
        assert math.isfinite(ts.coupon_rate)
    for q in bundle.quotes:
        if q.clean_price is not None:
            assert math.isfinite(q.clean_price)
        if q.yield_rate is not None:
            assert math.isfinite(q.yield_rate)
    for b in bundle.bids:
        assert math.isfinite(b.quantity)


def test_solve_ytm_adversarial_inputs_raise_typed_errors() -> None:
    """Adversarial prices (NaN, <= 0, huge) raise ConvergenceError or ValidationError."""
    bond = TermSheet(
        bond_id="ADV_YTM",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_rate=0.07,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    settle = date(2026, 12, 4)

    with pytest.raises(BondsmithError):
        solve_ytm(bond, settle)

    for bad_px in (0.0, -5.0, float("nan"), float("inf"), 1e300):
        with pytest.raises(ConvergenceError):
            solve_ytm(bond, settle, dirty_price=bad_px)
