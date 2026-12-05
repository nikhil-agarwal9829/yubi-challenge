"""FastAPI application factory: versioned /api/v1 endpoints, RFC 7807 errors, & static UI."""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from bondsmith.api.schemas import (
    CashFlowsRequest,
    CurveBootstrapRequest,
    DemandRequest,
    RiskRequest,
    ScenarioRequest,
    SinglePriceRequest,
    YieldSolveRequest,
    ZSpreadRequest,
)
from bondsmith.conventions import (
    BDC_REGISTRY,
    CALENDAR_REGISTRY,
    DAY_COUNT_REGISTRY,
    PRESET_REGISTRY,
)
from bondsmith.curves import (
    INTERPOLATION_REGISTRY,
    bootstrap_curve,
    compute_zspread,
    evaluate_discount_factor,
    evaluate_zero_rate,
    fit_nss,
    price_off_curve,
)
from bondsmith.demand import analyze_demand
from bondsmith.domain.enums import CouponType
from bondsmith.domain.errors import BondsmithError, IngestionError, ValidationError
from bondsmith.domain.models import Curve, CurvePoint, TermSheet
from bondsmith.domain.settlement import resolve_settlement_date
from bondsmith.ingest.pipeline import ingest_file
from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.pricing import (
    BACKEND_REGISTRY,
    default_batch_backend_name,
    price_bond,
    resolve_backend,
    solve_ytm,
)
from bondsmith.scenarios import parse_shock_spec, run_scenario
from bondsmith.schedule import generate_schedule
from bondsmith.sim import (
    DEFAULT_VALUATION_DATE,
    default_gsec_nss,
    generate_bidbook,
    generate_universe,
    sample_base_curve,
    sample_par_curve_points,
)
from bondsmith.version import APP_NAME, __version__

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_DEFAULT_MAX_BATCH_ROWS = 50_000


def _max_upload_bytes() -> int:
    raw = os.getenv("BONDSMITH_MAX_UPLOAD_BYTES")
    if raw and raw.strip():
        return max(1, int(raw))
    return _DEFAULT_MAX_UPLOAD_BYTES


def _max_batch_rows() -> int:
    raw = os.getenv("BONDSMITH_MAX_BATCH_ROWS")
    if raw and raw.strip():
        return max(1, int(raw))
    return _DEFAULT_MAX_BATCH_ROWS


def _problem_response(
    status_code: int,
    title: str,
    detail: str,
    request: Request | None = None,
    *,
    type_uri: str = "about:blank",
    errors: list[dict[str, str]] | None = None,
    request_id: str | None = None,
) -> JSONResponse:
    rid = request_id or (
        getattr(request.state, "request_id", None) if request is not None else None
    )
    body: dict[str, Any] = {
        "type": type_uri,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": str(request.url.path) if request is not None else "",
    }
    if rid:
        body["request_id"] = rid
    if errors:
        body["errors"] = errors
    return JSONResponse(
        status_code=status_code, content=body, media_type="application/problem+json"
    )


def _sanitize_temp_path(detail: str, tmp_path: Path, orig_name: str) -> str:
    """Replace any temporary server upload path references with the client's original filename."""
    cleaned = detail.replace(str(tmp_path.resolve()), orig_name)
    cleaned = cleaned.replace(str(tmp_path), orig_name)
    cleaned = cleaned.replace(tmp_path.name, orig_name)
    return cleaned


def _read_git_sha() -> str:
    """Return build-time BONDSMITH_GIT_SHA, live `.git/` short SHA, or 'unknown'."""
    env_sha = os.getenv("BONDSMITH_GIT_SHA", "").strip()
    if env_sha and env_sha.lower() != "unknown":
        return env_sha[:12]
    cur = Path(__file__).resolve()
    for parent in cur.parents:
        head_file = parent / ".git" / "HEAD"
        if not head_file.is_file():
            continue
        head = head_file.read_text(encoding="utf-8", errors="ignore").strip()
        if head.startswith("ref: "):
            ref_path = parent / ".git" / head[5:].strip()
            if ref_path.is_file():
                return ref_path.read_text(encoding="utf-8", errors="ignore").strip()[:12]
        elif len(head) >= 7:
            return head[:12]
        break
    return "unknown"


def _read_json_if_exists(rel_path: str) -> dict[str, Any] | None:
    cur = Path(__file__).resolve()
    for parent in (Path.cwd(), *cur.parents):
        cand = parent / rel_path
        if cand.is_file():
            try:
                raw: Any = json.loads(cand.read_text(encoding="utf-8"))
                return raw if isinstance(raw, dict) else None
            except (OSError, json.JSONDecodeError):
                return None
    return None


def _normalise_yield_input(raw_yield: float | None) -> float | None:
    if raw_yield is None:
        return None
    return raw_yield / 100.0 if abs(raw_yield) > 0.3 else raw_yield


def _build_cashflow_rows(
    bond: TermSheet,
    settlement_date: date | None,
    ytm: float | None,
) -> list[dict[str, Any]]:
    sched = generate_schedule(bond, settlement_date=settlement_date)
    dc = DAY_COUNT_REGISTRY.get(bond.day_count)
    eff_freq = float(bond.frequency if bond.frequency > 0 else 1)
    rows: list[dict[str, Any]] = []
    for cf in sched:
        row = cf.model_dump(mode="json")
        is_settled = bool(settlement_date is not None and cf.payment_date <= settlement_date)
        row["is_settled"] = is_settled
        if settlement_date is not None and cf.payment_date > settlement_date and ytm is not None:
            if bond.coupon_type == CouponType.TBILL_DISCOUNT:
                t_val = dc.year_fraction(settlement_date, cf.payment_date)
                df_val = max(0.0, 1.0 - ytm * t_val)
            else:
                t_val = dc.year_fraction(
                    settlement_date,
                    cf.payment_date,
                    ref_start=cf.reference_start,
                    ref_end=cf.reference_end,
                    freq=bond.frequency,
                )
                base = 1.0 + ytm / eff_freq
                df_val = math.pow(base, -eff_freq * t_val) if base > 0.0 else 0.0
            pv_val = 0.0 if cf.is_ex_dividend else cf.total_amount * df_val
            row["time_years"] = t_val
            row["discount_factor"] = df_val
            row["pv"] = pv_val
        else:
            row["time_years"] = None
            row["discount_factor"] = None
            row["pv"] = None
        rows.append(row)
    return rows


def _price_yield_profile(
    bond: TermSheet, settlement_date: date, center_ytm: float
) -> list[dict[str, float]]:
    if bond.coupon_type == CouponType.TBILL_DISCOUNT:
        lo = max(0.001, center_ytm - 0.03)
        hi = center_ytm + 0.03
    else:
        lo = max(-0.015, center_ytm - 0.04)
        hi = min(0.35, center_ytm + 0.04)
    n_pts = 17
    step = (hi - lo) / (n_pts - 1) if hi > lo else 0.0025
    pts: list[dict[str, float]] = []
    for idx in range(n_pts):
        yv = lo + idx * step
        try:
            r = price_bond(bond, settlement_date, ytm=yv, backend="scalar")
            pts.append(
                {
                    "ytm": float(r.ytm),
                    "ytm_pct": float(r.ytm * 100.0),
                    "clean_price": float(r.clean_price),
                    "dirty_price": float(r.dirty_price),
                }
            )
        except BondsmithError:
            continue
    return pts


def _resolve_curve_input(
    points: list[CurvePoint] | None,
    *,
    as_of_date: date | None,
    interpolation: str,
    day_count: str = "ACT/365F",
) -> Curve:
    if points:
        resolved_as_of = as_of_date or points[0].as_of_date
        return bootstrap_curve(
            points, as_of_date=resolved_as_of, interpolation=interpolation, day_count=day_count
        )
    resolved_as_of = as_of_date or DEFAULT_VALUATION_DATE
    par_pts = sample_par_curve_points(default_gsec_nss(resolved_as_of))
    return bootstrap_curve(
        par_pts, as_of_date=resolved_as_of, interpolation=interpolation, day_count=day_count
    )


async def _save_temp_upload(upload: UploadFile) -> tuple[Path, str]:
    max_bytes = _max_upload_bytes()
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 256)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise StarletteHTTPException(
                status_code=413,
                detail=f"Upload exceeds limit of {max_bytes:,} bytes",
            )
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        raise ValidationError("Uploaded file is empty")
    suffix = Path(upload.filename or "upload.csv").suffix or ".csv"
    fd, tmp_name = tempfile.mkstemp(prefix="bondsmith_api_", suffix=suffix)
    os.close(fd)
    tmp_path = Path(tmp_name)
    tmp_path.write_bytes(raw)
    return tmp_path, (upload.filename or f"upload{suffix}")


def _sample_pricer_bonds() -> list[dict[str, Any]]:
    return [
        {
            "label": "7.26% GOI 2033 (IN_GSEC)",
            "settlement_date": DEFAULT_VALUATION_DATE.isoformat(),
            "ytm": 0.0715,
            "bond": {
                "bond_id": "IN0020230085",
                "instrument_type": "gsec",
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
            },
        },
        {
            "label": "182D T-Bill 2027 (IN_TBILL)",
            "settlement_date": DEFAULT_VALUATION_DATE.isoformat(),
            "ytm": 0.0682,
            "bond": {
                "bond_id": "TBILL_182D_2027",
                "instrument_type": "tbill",
                "coupon_type": "tbill_discount",
                "issue_date": "2026-10-15",
                "maturity_date": "2027-04-15",
                "coupon_rate": 0.0,
                "frequency": 0,
                "day_count": "ACT/365F",
                "business_day_convention": "Following",
                "calendar": "IN_NSE",
                "preset": "IN_TBILL",
            },
        },
        {
            "label": "8.15% SEBI Corp 2031 (IN_CORP_SEBI)",
            "settlement_date": DEFAULT_VALUATION_DATE.isoformat(),
            "ytm": 0.0795,
            "bond": {
                "bond_id": "SEBI_CORP_2031",
                "instrument_type": "corp_bond",
                "issue_date": "2024-05-15",
                "maturity_date": "2031-05-15",
                "coupon_rate": 0.0815,
                "frequency": 1,
                "day_count": "ACT/ACT_ICMA",
                "business_day_convention": "Following",
                "calendar": "IN_NSE",
                "settlement_days": 1,
                "record_date_days": 15,
                "preset": "IN_CORP_SEBI",
            },
        },
        {
            "label": "4.25% US Treasury 2034 (US_TSY)",
            "settlement_date": DEFAULT_VALUATION_DATE.isoformat(),
            "ytm": 0.0432,
            "bond": {
                "bond_id": "US912828ZT04",
                "instrument_type": "fixed_rate",
                "issue_date": "2024-05-15",
                "maturity_date": "2034-05-15",
                "coupon_rate": 0.0425,
                "frequency": 2,
                "day_count": "ACT/ACT_ICMA",
                "business_day_convention": "Following",
                "calendar": "US_SIFMA",
                "preset": "US_TSY",
            },
        },
    ]


def create_app() -> FastAPI:
    """Build and configure the Bondsmith FastAPI application."""
    application = FastAPI(
        title="Bondsmith API",
        version=__version__,
        description="Deterministic, high-throughput bond pricing engine.",
    )

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next: Any) -> Any:
        request.state.request_id = uuid.uuid4().hex[:12]
        return await call_next(request)

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "field": ".".join(str(p) for p in err.get("loc", ())),
                "message": str(err.get("msg", "Invalid value")),
            }
            for err in exc.errors()
        ]
        return _problem_response(
            422,
            "Unprocessable Entity",
            "Request validation failed.",
            request,
            type_uri="https://bondsmith.local/errors/validation",
            errors=errors,
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        title = "Payload Too Large" if exc.status_code == 413 else "HTTP Error"
        return _problem_response(
            exc.status_code,
            title,
            str(exc.detail),
            request,
            type_uri=f"https://bondsmith.local/errors/http-{exc.status_code}",
        )

    @application.exception_handler(BondsmithError)
    async def handle_domain_error(request: Request, exc: BondsmithError) -> JSONResponse:
        status = 400 if isinstance(exc, IngestionError) else 422
        return _problem_response(
            status,
            type(exc).__name__,
            str(exc),
            request,
            type_uri=f"https://bondsmith.local/errors/{type(exc).__name__}",
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        _ = exc
        rid = getattr(request.state, "request_id", None) or uuid.uuid4().hex[:12]
        return _problem_response(
            500,
            "Internal Server Error",
            f"An unexpected internal error occurred (request_id={rid}).",
            request,
            type_uri="https://bondsmith.local/errors/internal",
            request_id=rid,
        )

    @application.get("/api/v1/health", tags=["system"])
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok", "service": APP_NAME, "version": __version__})

    @application.get("/api/v1/version", tags=["system"])
    def version() -> JSONResponse:
        resolved_batch = resolve_backend(None, batch=True).name
        parity_data = _read_json_if_exists("benchmarks/parity_report.json")
        bench_data = _read_json_if_exists("benchmarks/results.json")
        bench_summary: dict[str, Any] | None = None
        if bench_data is not None:
            bench_summary = {
                "environment": bench_data.get("environment", {}),
                "end_to_end_cold": bench_data.get("end_to_end_cold", {}),
                "file_pipeline_100k_csv": bench_data.get("file_pipeline_100k_csv", {}),
                "throughput": {
                    k: v
                    for k, v in (bench_data.get("throughput") or {}).items()
                    if k in ("10000", "100000", "1000000")
                },
                "single_bond_latency_us": bench_data.get("single_bond_latency_us", {}),
            }
        return JSONResponse(
            {
                "service": APP_NAME,
                "version": __version__,
                "git_sha": _read_git_sha(),
                "backends": list(BACKEND_REGISTRY.keys()),
                "default_batch_backend": default_batch_backend_name(),
                "active_batch_backend": resolved_batch,
                "max_upload_bytes": _max_upload_bytes(),
                "max_batch_rows": _max_batch_rows(),
                "parity_summary": parity_data,
                "benchmark_summary": bench_summary,
            }
        )

    @application.get("/api/v1/presets", tags=["conventions"])
    def list_presets() -> JSONResponse:
        presets: list[dict[str, Any]] = []
        for name in list(PRESET_REGISTRY.keys()):
            p = PRESET_REGISTRY.get(name)
            presets.append(
                {
                    "name": p.name,
                    "currency": p.currency,
                    "market": p.market,
                    "instrument_type": p.instrument_type.value,
                    "coupon_type": p.coupon_type.value,
                    "frequency": p.frequency,
                    "day_count": p.day_count,
                    "business_day_convention": p.business_day_convention,
                    "maturity_bdc": p.maturity_bdc,
                    "calendar": p.calendar,
                    "settlement_days": p.settlement_days,
                    "record_date_days": p.record_date_days,
                    "citation": p.citation,
                }
            )
        return JSONResponse({"presets": presets, "samples": _sample_pricer_bonds()})

    @application.get("/api/v1/conventions", tags=["conventions"])
    def list_conventions() -> JSONResponse:
        return JSONResponse(
            {
                "day_counts": list(DAY_COUNT_REGISTRY.keys()),
                "business_day_conventions": list(BDC_REGISTRY.keys()),
                "calendars": list(CALENDAR_REGISTRY.keys()),
                "interpolations": list(INTERPOLATION_REGISTRY.keys()),
                "presets": list(PRESET_REGISTRY.keys()),
                "backends": list(BACKEND_REGISTRY.keys()),
                "default_valuation_date": DEFAULT_VALUATION_DATE.isoformat(),
            }
        )

    @application.post("/api/v1/price", tags=["pricing"])
    def api_price(req: SinglePriceRequest) -> JSONResponse:
        if req.curve_points:
            curve = _resolve_curve_input(
                req.curve_points,
                as_of_date=req.settlement_date,
                interpolation=req.interpolation,
            )
            res = price_off_curve(req.bond, req.settlement_date, curve, spread_bps=req.spread_bps)
        else:
            res = price_bond(
                req.bond,
                req.settlement_date,
                ytm=req.ytm,
                clean_price=req.clean_price,
                dirty_price=req.dirty_price,
                backend=req.backend,
            )
        payload = res.model_dump(mode="json")
        if req.include_cashflows:
            payload["cashflows"] = _build_cashflow_rows(req.bond, req.settlement_date, res.ytm)
        if req.include_price_yield_curve:
            payload["price_yield_curve"] = _price_yield_profile(
                req.bond, req.settlement_date, res.ytm
            )
        return JSONResponse(payload)

    @application.post("/api/v1/yield", tags=["pricing"])
    def api_yield(req: YieldSolveRequest) -> JSONResponse:
        if req.backend is not None and req.backend != "scalar":
            res = price_bond(
                req.bond,
                req.settlement_date,
                clean_price=req.clean_price,
                dirty_price=req.dirty_price,
                backend=req.backend,
            )
            return JSONResponse(
                {
                    "bond_id": res.bond_id,
                    "settlement_date": res.settlement_date.isoformat(),
                    "ytm": res.ytm,
                    "iterations": None,
                    "method": res.backend_used,
                    "clean_price": res.clean_price,
                    "dirty_price": res.dirty_price,
                    "accrued_interest": res.accrued_interest,
                    "macaulay_duration": res.macaulay_duration,
                    "modified_duration": res.modified_duration,
                    "convexity": res.convexity,
                    "dv01": res.dv01,
                    "yield_elasticity": res.yield_elasticity,
                }
            )
        yres = solve_ytm(
            req.bond,
            req.settlement_date,
            clean_price=req.clean_price,
            dirty_price=req.dirty_price,
        )
        priced = price_bond(req.bond, req.settlement_date, ytm=yres.ytm, backend="scalar")
        return JSONResponse(
            {
                "bond_id": req.bond.bond_id,
                "settlement_date": req.settlement_date.isoformat(),
                "ytm": yres.ytm,
                "iterations": yres.iterations,
                "method": yres.method,
                "clean_price": yres.clean_price,
                "dirty_price": yres.dirty_price,
                "accrued_interest": priced.accrued_interest,
                "macaulay_duration": priced.macaulay_duration,
                "modified_duration": priced.modified_duration,
                "convexity": priced.convexity,
                "dv01": priced.dv01,
                "yield_elasticity": priced.yield_elasticity,
            }
        )

    @application.post("/api/v1/risk", tags=["pricing"])
    def api_risk(req: RiskRequest) -> JSONResponse:
        priced = price_bond(req.bond, req.settlement_date, ytm=req.ytm, backend=req.backend)
        return JSONResponse(
            {
                "bond_id": priced.bond_id,
                "settlement_date": priced.settlement_date.isoformat(),
                "ytm": priced.ytm,
                "clean_price": priced.clean_price,
                "dirty_price": priced.dirty_price,
                "accrued_interest": priced.accrued_interest,
                "macaulay_duration": priced.macaulay_duration,
                "modified_duration": priced.modified_duration,
                "convexity": priced.convexity,
                "dv01": priced.dv01,
                "yield_elasticity": priced.yield_elasticity,
                "backend_used": priced.backend_used,
            }
        )

    @application.post("/api/v1/cashflows", tags=["pricing"])
    def api_cashflows(req: CashFlowsRequest) -> JSONResponse:
        rows = _build_cashflow_rows(req.bond, req.settlement_date, req.ytm)
        return JSONResponse(
            {
                "bond_id": req.bond.bond_id,
                "settlement_date": req.settlement_date.isoformat() if req.settlement_date else None,
                "count": len(rows),
                "cashflows": rows,
            }
        )

    @application.post("/api/v1/ingest/preview", tags=["ingestion"])
    async def api_ingest_preview(
        file: Annotated[UploadFile, File(...)],
        rate_unit: Annotated[Literal["auto", "percent", "decimal", "bps"], Form()] = "auto",
        dayfirst: Annotated[bool, Form()] = True,
        preset: Annotated[str | None, Form()] = None,
    ) -> JSONResponse:
        tmp_path, orig_name = await _save_temp_upload(file)
        try:
            bundle = ingest_file(
                tmp_path,
                rate_unit=rate_unit,
                dayfirst=dayfirst,
                preset=preset or None,
            )
            if bundle.report.rows_read > _max_batch_rows():
                raise ValidationError(
                    f"Batch row count {bundle.report.rows_read:,} exceeds limit of "
                    f"{_max_batch_rows():,}"
                )
            rep_dict = bundle.report.model_dump(mode="json")
            rep_dict["source_file"] = orig_name
            sample_records: list[dict[str, Any]]
            if bundle.term_sheets:
                sample_records = [m.model_dump(mode="json") for m in bundle.term_sheets[:25]]
            elif bundle.quotes:
                sample_records = [m.model_dump(mode="json") for m in bundle.quotes[:25]]
            elif bundle.curve_points:
                sample_records = [m.model_dump(mode="json") for m in bundle.curve_points[:50]]
            else:
                sample_records = [m.model_dump(mode="json") for m in bundle.bids[:250]]
            return JSONResponse(
                {
                    "report": rep_dict,
                    "sample_records": sample_records,
                }
            )
        except BondsmithError as exc:
            raise type(exc)(_sanitize_temp_path(str(exc), tmp_path, orig_name)) from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    @application.post("/api/v1/batch", tags=["pricing"])
    async def api_batch(
        file: Annotated[UploadFile, File(...)],
        settle: Annotated[str | None, Form()] = None,
        default_yield: Annotated[float | None, Form()] = 0.0725,
        backend: Annotated[str | None, Form()] = None,
        rate_unit: Annotated[Literal["auto", "percent", "decimal", "bps"], Form()] = "auto",
        dayfirst: Annotated[bool, Form()] = True,
        preset: Annotated[str | None, Form()] = None,
    ) -> JSONResponse:
        if default_yield is not None and not math.isfinite(default_yield):
            raise ValidationError("default_yield must be finite (NaN/inf forbidden)")
        tmp_path, orig_name = await _save_temp_upload(file)
        try:
            cli_settle = date.fromisoformat(settle.strip()) if settle and settle.strip() else None
        except ValueError as exc:
            tmp_path.unlink(missing_ok=True)
            raise ValidationError(f"Invalid settle date {settle!r}; expected YYYY-MM-DD") from exc

        try:
            t0 = time.perf_counter()
            try:
                bundle = ingest_file(
                    tmp_path,
                    rate_unit=rate_unit,
                    dayfirst=dayfirst,
                    preset=preset or None,
                )
            except BondsmithError as exc:
                raise type(exc)(_sanitize_temp_path(str(exc), tmp_path, orig_name)) from exc
            if bundle.report.rows_read > _max_batch_rows():
                raise ValidationError(
                    f"Batch row count {bundle.report.rows_read:,} exceeds limit of "
                    f"{_max_batch_rows():,}"
                )
            rep_dict = bundle.report.model_dump(mode="json")
            rep_dict["source_file"] = orig_name

            fallback_y = _normalise_yield_input(default_yield)
            quotes_by_id = {q.bond_id: q for q in bundle.quotes}
            backend_impl = resolve_backend(backend, batch=True)

            valid_items: list[tuple[TermSheet, date, str, float]] = []
            warnings: list[str] = list(bundle.report.warnings)

            for ts in bundle.term_sheets:
                qt = quotes_by_id.get(ts.bond_id)
                try:
                    resolved_dt = resolve_settlement_date(
                        quote_settlement_date=qt.settlement_date if qt else None,
                        trade_date=qt.trade_date if qt else None,
                        settlement_days=ts.settlement_days,
                        cli_valuation_date=cli_settle or DEFAULT_VALUATION_DATE,
                    )
                    if qt is not None and qt.yield_rate is not None:
                        q_mode, q_val = "yield", float(qt.yield_rate)
                    elif qt is not None and qt.clean_price is not None:
                        q_mode, q_val = "clean_price", float(qt.clean_price)
                    elif qt is not None and qt.dirty_price is not None:
                        q_mode, q_val = "dirty_price", float(qt.dirty_price)
                    elif fallback_y is not None:
                        q_mode, q_val = "yield", float(fallback_y)
                    else:
                        raise ValidationError(
                            f"Bond {ts.bond_id} has no quote and no fallback yield"
                        )
                    valid_items.append((ts, resolved_dt, q_mode, q_val))
                except BondsmithError as exc:
                    warnings.append(f"{ts.bond_id}: {exc}")

            groups: dict[str, list[tuple[int, TermSheet, date, float]]] = {}
            for pos, (ts, resolved_dt, q_mode, q_val) in enumerate(valid_items):
                groups.setdefault(q_mode, []).append((pos, ts, resolved_dt, q_val))

            row_by_pos: dict[int, dict[str, Any]] = {}
            for q_mode, items in groups.items():
                b_sub = [item[1] for item in items]
                d_sub = [item[2] for item in items]
                vals = [item[3] for item in items]
                kwargs: dict[str, Any] = {
                    "ytms": vals if q_mode == "yield" else None,
                    "clean_prices": vals if q_mode == "clean_price" else None,
                    "dirty_prices": vals if q_mode == "dirty_price" else None,
                    "compute_risk": True,
                }
                batch_res = backend_impl.price_batch(b_sub, d_sub, **kwargs)
                for idx_local, (pos, ts, resolved_dt, _) in enumerate(items):
                    ytm_val = float(batch_res.ytms[idx_local])
                    if not math.isfinite(ytm_val):
                        warnings.append(f"{ts.bond_id}: YTM solver failed to converge")
                        continue
                    row_by_pos[pos] = {
                        "bond_id": ts.bond_id,
                        "settlement_date": resolved_dt.isoformat(),
                        "clean_price": round(float(batch_res.clean_prices[idx_local]), 8),
                        "dirty_price": round(float(batch_res.dirty_prices[idx_local]), 8),
                        "accrued_interest": round(float(batch_res.accrued_interests[idx_local]), 8),
                        "ytm": round(ytm_val, 10),
                        "macaulay_duration": round(
                            float(batch_res.macaulay_durations[idx_local]), 8
                        ),
                        "modified_duration": round(
                            float(batch_res.modified_durations[idx_local]), 8
                        ),
                        "convexity": round(float(batch_res.convexities[idx_local]), 8),
                        "dv01": round(float(batch_res.dv01s[idx_local]), 8),
                        "yield_elasticity": round(
                            float(batch_res.yield_elasticities[idx_local]), 8
                        ),
                        "quote_source": "fallback" if q_mode == "yield" else q_mode,
                        "backend": backend_impl.name,
                    }

            results = [row_by_pos[p] for p in sorted(row_by_pos)]
            elapsed_sec = max(1e-6, time.perf_counter() - t0)
            hash_rows = [{k: v for k, v in r.items() if k != "backend"} for r in results]
            output_sha256 = sha256_hex(canonical_json_bytes({"results": hash_rows}))
            return JSONResponse(
                {
                    "report": rep_dict,
                    "results": results,
                    "bonds_priced": len(results),
                    "backend_used": backend_impl.name,
                    "output_sha256": output_sha256,
                    "elapsed_ms": elapsed_sec * 1000.0,
                    "throughput_bps": len(results) / elapsed_sec,
                    "warnings": warnings,
                }
            )
        finally:
            tmp_path.unlink(missing_ok=True)

    @application.post("/api/v1/curve/bootstrap", tags=["curves"])
    def api_curve_bootstrap(req: CurveBootstrapRequest) -> JSONResponse:
        if not req.points and not req.simulate:
            raise ValidationError("Supply curve points or set simulate=true")
        curve = _resolve_curve_input(
            req.points,
            as_of_date=req.as_of_date,
            interpolation=req.interpolation,
            day_count=req.day_count,
        )
        nss_model = None
        if req.fit_nss and len(curve.points) >= 4:
            nss_model = fit_nss(curve.points, as_of_date=curve.as_of_date)

        tenors = [p.tenor_years for p in curve.points]
        zeros = [
            float(p.zero_rate)
            if p.zero_rate is not None
            else (
                -math.log(float(p.discount_factor)) / p.tenor_years
                if p.discount_factor is not None
                else 0.0
            )
            for p in curve.points
        ]
        dfs = [
            float(p.discount_factor)
            if p.discount_factor is not None
            else math.exp(-zeros[idx] * p.tenor_years)
            for idx, p in enumerate(curve.points)
        ]
        max_t = max(tenors)
        grid_tenors = sorted(
            {round(t, 4) for t in [0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 15.0, 20.0, 30.0]}
            | set(tenors)
        )
        grid = []
        for t in grid_tenors:
            if t > max_t + 0.01:
                continue
            zr = evaluate_zero_rate(t, tenors, zeros, dfs, curve.interpolation)
            df = evaluate_discount_factor(t, tenors, zeros, dfs, curve.interpolation)
            grid.append(
                {
                    "tenor_years": t,
                    "zero_rate": zr,
                    "discount_factor": df,
                    "nss_zero_rate": nss_model.zero_rate(t) if nss_model is not None else None,
                }
            )
        return JSONResponse(
            {
                "curve": curve.model_dump(mode="json"),
                "grid": grid,
                "nss": nss_model.model_dump(mode="json") if nss_model is not None else None,
            }
        )

    @application.post("/api/v1/zspread", tags=["curves"])
    def api_zspread(req: ZSpreadRequest) -> JSONResponse:
        curve = _resolve_curve_input(
            req.curve_points,
            as_of_date=req.settlement_date,
            interpolation=req.interpolation,
        )
        z_bps = compute_zspread(
            req.bond,
            req.settlement_date,
            curve,
            clean_price=req.clean_price,
            dirty_price=req.dirty_price,
        )
        repriced = price_off_curve(req.bond, req.settlement_date, curve, spread_bps=z_bps)
        return JSONResponse(
            {
                "bond_id": req.bond.bond_id,
                "settlement_date": req.settlement_date.isoformat(),
                "z_spread_bps": z_bps,
                "z_spread": z_bps / 10000.0,
                "clean_price": repriced.clean_price,
                "dirty_price": repriced.dirty_price,
                "implied_ytm": repriced.ytm,
                "interpolation": curve.interpolation,
            }
        )

    @application.post("/api/v1/scenario", tags=["risk"])
    def api_scenario(req: ScenarioRequest) -> JSONResponse:
        settle = req.settlement_date or DEFAULT_VALUATION_DATE
        if req.bonds:
            portfolio = list(req.bonds)
        elif req.use_sample:
            cand = generate_universe(18, seed=42, as_of_date=settle)
            portfolio = [
                b
                for b in cand
                if b.issue_date <= settle < b.maturity_date
                and b.coupon_type != CouponType.TBILL_DISCOUNT
            ][:10]
        else:
            raise ValidationError("Supply portfolio bonds or set use_sample=true")

        base_curve = (
            _resolve_curve_input(
                req.curve_points, as_of_date=settle, interpolation=req.interpolation
            )
            if req.curve_points
            else sample_base_curve(settle, interpolation=req.interpolation)
        )
        shock_obj = parse_shock_spec(req.shock)
        res = run_scenario(
            portfolio,
            base_curve,
            shock_obj,
            settle,
            nominals=req.nominals,
        )
        payload = res.model_dump(mode="json")
        payload["shock_details"] = {
            "name": shock_obj.name,
            "kind": shock_obj.kind,
            "magnitude_bps": shock_obj.magnitude_bps,
            "spread_widening_bps": shock_obj.spread_widening_bps,
            "pivot_tenor_years": shock_obj.pivot_tenor_years,
        }
        return JSONResponse(payload)

    @application.post("/api/v1/demand", tags=["demand"])
    def api_demand(req: DemandRequest) -> JSONResponse:
        settle = req.settlement_date or DEFAULT_VALUATION_DATE
        if req.bids:
            bids = list(req.bids)
            bond = req.bond
        elif req.simulate:
            bids = generate_bidbook(issue_id="GOI_2036_730", n_bids=80, fair_yield=0.073, seed=42)
            bond = req.bond or TermSheet(
                bond_id="GOI_2036_730",
                issue_date=date(2026, 2, 1),
                maturity_date=date(2036, 2, 1),
                coupon_rate=0.073,
                frequency=2,
                day_count="30/360_US",
                business_day_convention="Following",
                calendar="IN_NSE",
                preset="IN_GSEC",
            )
        else:
            raise ValidationError("Supply bids or set simulate=true")

        eff_issue_size = (
            float(req.issue_size)
            if req.issue_size is not None
            else max(1.0, round(0.65 * sum(b.quantity for b in bids), 2))
        )
        res = analyze_demand(
            bids,
            eff_issue_size,
            bond=bond,
            settlement_date=settle if bond is not None else None,
            mode=req.mode,
            window_bps=req.arc_window_bps,
        )
        return JSONResponse(res.model_dump(mode="json"))

    if WEB_DIR.is_dir():
        application.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")

    return application


app = create_app()
