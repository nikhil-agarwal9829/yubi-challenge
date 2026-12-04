# Bondsmith Pricing, Yield & Convention Specification

This document specifies the exact mathematical pricing, schedule, day-count, and yield discounting conventions implemented in Bondsmith (`src/bondsmith/`), how they relate to QuantLib and street conventions on irregular periods, and how new conventions are plugged in.

---

## 1. Pricing & Yield-to-Maturity Discounting Convention

Given a canonical `TermSheet` with compounding frequency $f \in \{1, 2, 4, 12\}$ (or $f=1$ for `ZERO`), settlement date $t_s$, remaining future cash flows $(t_k, CF_k)$ for payment dates $p_k > t_s$:

$$\text{Dirty}(y) = \sum_{k \ge 1} CF_k \cdot \left(1 + \frac{y}{f}\right)^{-f \cdot t_k}, \qquad \text{Clean}(y) = \text{Dirty}(y) - \text{AI}(t_s)$$

subject to domain constraint $1 + \frac{y}{f} > 0$.

### Cumulative Time Grid $t_k$ (QuantLib-Compatible Period Compounding)
Bondsmith builds cumulative year fractions sequentially from $d_0 = t_s$ across remaining cash flows:

$$t_0 = 0, \qquad t_k = t_{k-1} + \Delta t_k, \qquad d_{k-1} = p_{k-1}$$

For each coupon-bearing cash flow with unadjusted accrual period $[a_k, b_k]$, notional reference bounds $[r_k^{\text{start}}, r_k^{\text{end}}]$, and business-day-adjusted payment date $p_k$:

1. **Period-Additivity Compounding (Default for Coupons when $a_k \le d_{k-1}$ or $|a_k - d_{k-1}| \le 14\text{d}$):**
   $$\Delta t_k = \text{DCF}(a_k, p_k) - \text{DCF}(a_k, d_{k-1})$$
   This reproduces QuantLib's `CashFlows::npv` / `FixedRateBond` discounting identically across all day counts (`30/360_US`, `30/360_US_SIA`, `30E/360`, `ACT/ACT_ICMA`, `ACT/ACT_ISDA`, `ACT/365F`, `ACT/360`), preserving:
   - **Day-31 non-additivity in `30/360`:** Settling on the 31st gives $\text{DCF}(a_1, t_s) + \Delta t_1 = \text{DCF}(a_1, p_1)$, avoiding 1-day drift on regular coupons.
   - **Holiday-shifted intermediate coupons (`Following` / `ModifiedFollowing` / `Preceding`):** When $p_{k-1}$ rolls past $a_k$ (e.g. Feb 28 Sunday $\to$ Feb 29 Monday) or rolls backward before $a_k$ (`Preceding` rolling 1st $\to$ 31st), anchoring $\Delta t_k$ at $a_k$ keeps period lengths consistent with QuantLib's `Coupon` cashflow engine.
   - **Settlement between $b_1$ and $p_1$:** Because $d_0 = t_s$ is *not* clamped to $b_1$ inside $\Delta t_1$ (only accrued interest stops accruing at $b_1$), remaining discount time equals actual time to $p_1$.

2. **Direct Spanning (Zero-Coupon Bonds / Long Uncoupled Intervals):**
   $$\Delta t_k = \text{DCF}(d_{k-1}, p_k)$$

---

## 2. Accrued Interest & Ex-Dividend Rule

For the current coupon period containing $t_s$ ($p_k > t_s$):
- Effective accrual stop date: $e = \min(t_s, b_k)$ (no interest accrues during a holiday payment roll after $b_k$).
- **Regular coupon period:**
  - `ACT/ACT_ICMA`:
    $$\text{AI}(t_s) = \text{Coupon}_k \cdot \frac{\text{DCF}_{\text{ICMA}}(a_k, e;\, r_k^{\text{start}}, r_k^{\text{end}}, f)}{\text{DCF}_{\text{ICMA}}(a_k, b_k;\, r_k^{\text{start}}, r_k^{\text{end}}, f)}$$
  - Other conventions: $\text{AI}(t_s) = \text{Notional} \cdot c_k \cdot \text{DCF}(a_k, e)$.
- **Ex-dividend window** ($p_k - \text{ex\_days} \le t_s < p_k$, where `ex_days` resolves from `ex_coupon_days` or `record_date_days`):
  - The upcoming coupon is dropped from buyer cash flows and accrued interest becomes **negative** ($\text{AI}(t_s) = -(\text{Coupon}_k - \text{CumInterest})$).

---

## 3. QuantLib Compounded Convention vs. Simple Street Convention

For **regular** periods without stubs or holiday shifts, Bondsmith's compounded DCF discounting coincides with the textbook ICMA / SIA street formula:

$$\text{Dirty}(y) = \sum_{k=1}^n \frac{CF_k}{(1 + y/f)^{k - 1 + w}}, \qquad w = 1 - \frac{\text{DCF}(a_1, t_s)}{\text{DCF}(a_1, b_1)}$$

They **diverge on irregular periods** as follows:
1. **Short/Long Front Stubs:** Simple street convention forces exponent $w \in [0, 1]$ using fixed period steps $(k - 1 + w)$, whereas QuantLib-compatible periodic compounding computes $t_1 = \text{DCF}(a_1, p_1) - \text{DCF}(a_1, t_s)$ via the true stub day-count fraction (or ICMA notional reference sub-periods) and compounds subsequent coupons at $\Delta t_k$.
2. **Holiday-Shifted Payment Dates (`Following` / `Preceding`):** Street convention prices off unadjusted coupon dates ($p_k = b_k$), whereas Bondsmith and QuantLib price off calendar-adjusted payment dates $p_k$ while holding accrual periods $[a_k, b_k]$ unadjusted.
3. **EOM Rule (`end_of_month=True`):** Bondsmith triggers calendar EOM only when the unadjusted maturity/anchor date is a calendar month-end (matching `ql.Schedule(..., ql.NullCalendar(), ..., eom=True)` rather than `WeekendsOnly.isEndOfMonth`, which flags Saturday Feb 28 in a leap year as business-EOM).

---

## 4. Known Day-Count & Treasury-Bill Conventions

- **`30/360_US` vs `30/360_US_SIA` vs `30E/360`:**
  - `30/360_US` (`BondBasis`): `D1 == 31 -> 30`; `D2 == 31 and D1 >= 30 -> 30`. Matches `ql.Thirty360(ql.Thirty360.BondBasis)`.
  - `30/360_US_SIA` (`USA`): Adds ISDA/SIA end-of-February rule before the 31st check. Matches `ql.Thirty360(ql.Thirty360.USA)`.
  - `30E/360` (`EurobondBasis`): `D1 == 31 -> 30`, `D2 == 31 -> 30`. Matches `ql.Thirty360(ql.Thirty360.EurobondBasis)`.
  - Note: Under all `30/360*` rules, `(start, end)` is evaluated directly without reversing `end < start`, preserving `day_count(Apr 1, Mar 31) == 0` under `30/360_US` for backward `Preceding` shifts.
- **Why `ACT/365L` Is Excluded from Automated QuantLib Parity:**
  - `ISDA 2006 §4.16(d)` (`ACT/365L`) uses denominator `366` for non-annual frequencies whenever `end.year` is a leap year (even Mar–Sep 2024), and `366` for annual frequencies when Feb 29 falls in `(start, end]`. QuantLib `1.44` provides `ActualActual.AFB` (which checks Feb 29 membership inside the literal interval regardless of frequency) and `Actual365Fixed`, neither of which equals `ISDA §4.16(d)` across frequencies. Therefore `ACT/365L` is verified against unit worked examples and Bondsmith's 50-digit `Decimal` oracle (`src/bondsmith/pricing/decimal_oracle.py`) rather than QuantLib.
- **Indian T-Bills (`IN_TBILL`):**
  - Priced via simple money-market true yield $P = FV / (1 + Y \cdot d / 365)$ on `ACT/365F` (`src/bondsmith/pricing/tbill.py`), with bank-discount quote conversion also supported.
- **Bootstrapped Par-Curve Instrument Conventions (`bootstrap_curve`):**
  - Every `par_yield` pillar is instantiated as a real dated `TermSheet` issued on `as_of_date` using the curve's `(day_count, frequency, business_day_convention, calendar)` (default: `30/360_US`, `frequency=2`, `Unadjusted`, `WeekendsOnly`) and evaluated with `extract_remaining_cashflows_and_times` (and `ACT/365F`/curve-`day_count` simple money-market discounting for tenors `<= 1/f`), ensuring par bonds sharing the curve's conventions reprice to `100.0` within `< 1e-8`.
- **Two Senses of "Price Elasticity" in Bondsmith:**
  - **Yield-price elasticity (fixed-income risk, `pricing/risk.py`):** $E_y = \frac{\partial P / P}{\partial y / y} = -D_{\text{mod}} \cdot y$ measuring bond percentage price sensitivity to yield shifts.
  - **Price elasticity of demand (primary auction demand book, `demand/elasticity.py`):** $\varepsilon_d = \frac{\%\Delta Q}{\%\Delta P} \le 0$ computed over an **explicit economic yield window** ($\pm 10\text{ bp}$ default around $y_{\text{clear}}$, mapped to $[P(y+w), P(y-w)]$ via `price_bond`, plus $\pm 5/\pm 10/\pm 25\text{ bp}$ sensitivity table and desk metric $\text{demand\_per\_bp} = (Q(P_{\text{lo}}) - Q(P_{\text{hi}})) / (2 w_{\text{bp}})$, making elasticity invariant to bid-splitting). **Point elasticity** smooths dense books (`n >= 8`) via Gaussian local-linear regression (zero affine bias) + antitonic PAVA projection + Fritsch-Carlson monotone PCHIP spline evaluated at `clearing_price`. Missing term sheets for yield bids trigger an explicit synthetic 10Y benchmark warning in `DemandResult.warnings` and `pricing_warnings`.
- **Execution Backends & Output Hash Invariance (`src/bondsmith/pricing/backends.py`):**
  - `BACKEND_REGISTRY` exposes `scalar` (pure-Python reference), `numpy` (Struct-of-Arrays vectorised), and `numba` (`@njit(cache=True)` LLVM kernels with strict `fastmath=False`), plus LRU `SCHEDULE_CACHE` keyed by immutable TermSheet + settlement attributes.
  - `run_folder` computes `output_sha256` from the canonical numerical valuation rows excluding the `"backend"` execution label, guaranteeing bit-identical `output_sha256` regardless of whether `scalar`, `numpy`, or `numba` executes the batch.

---

## 5. Adding a New Convention Strategy (Plugin Architecture)

Every convention category uses a generic typed `Registry[T]` (`src/bondsmith/conventions/registry.py`):

1. **New Day-Count Convention:** Subclass `DayCountConvention` in `src/bondsmith/conventions/day_count.py`, implement `year_fraction(start, end, *, ref_start=None, ref_end=None, freq=2) -> float`, add matching logic to `_decimal_dcf` in `src/bondsmith/pricing/decimal_oracle.py`, and register in `DAY_COUNT_REGISTRY` (plus an alias in `src/bondsmith/ingest/normalise.py` if needed) + 1 unit test.
2. **New Business-Day Rule:** Subclass `BusinessDayRule` in `src/bondsmith/conventions/business_day.py`, implement `adjust(d, calendar) -> date`, register in `BDC_REGISTRY` + 1 unit test.
3. **New Offline Holiday Calendar:** Add a pinned CSV in `data/reference/calendars/` + citation in `data/reference/SOURCES.md`, instantiate `CSVHolidayCalendar(name, csv_path)` in `src/bondsmith/conventions/calendar.py`, and register in `CALENDAR_REGISTRY`.
4. **New Market Preset:** Register a `MarketPreset` instance in `src/bondsmith/conventions/presets.py` (`PRESET_REGISTRY`) referencing registered day-count, BDC, calendar, and settlement rules.
