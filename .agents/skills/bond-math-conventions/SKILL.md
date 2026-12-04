---
name: bond-math-conventions
description: Reference for fixed-income math used by the Bondsmith pricing engine — day-count fractions (ACT/365F, ACT/360, 30/360 US, 30E/360, ACT/ACT ICMA and ISDA), coupon schedule generation, business-day adjustment, accrued interest, clean/dirty price, yield-to-maturity solving, duration, convexity, DV01, price elasticity and Indian market (SEBI/RBI) conventions. Use whenever writing or reviewing any pricing, schedule, day-count or yield code.
---

# Bond Math & Conventions

## Goal
Implement fixed-income math exactly as market standards define it, so results match QuantLib to within 1e-8 per 100 face value.

## 1. Day-count fractions (DCF) — implement each as a strategy class
Let (Y1,M1,D1) = start date, (Y2,M2,D2) = end date.
- **ACT/365F**: actual_days / 365
- **ACT/360**: actual_days / 360
- **30/360 US (Bond Basis)**: if D1 == 31 → D1 = 30; if D2 == 31 and D1 >= 30 → D2 = 30.
  DCF = (360·(Y2−Y1) + 30·(M2−M1) + (D2−D1)) / 360.
  (The SIA variant also has an end-of-February rule — implement it as a separate class `Thirty360US_SIA` and document the difference.)
- **30E/360 (Eurobond)**: if D1 == 31 → 30; if D2 == 31 → 30. Same formula.
- **ACT/ACT ICMA**: DCF = days_in_accrual / (freq × days_in_reference_coupon_period). Needs the reference period → the schedule must pass it in. Handle short/long stubs by splitting into notional periods.
- **ACT/ACT ISDA**: split the interval by calendar year: days_in_non_leap/365 + days_in_leap/366.

Common bug to watch for: mixing ICMA and ISDA; QuantLib name for ICMA is `ActualActual(ActualActual.ISMA)` / `.Bond`.

## 2. Schedule generation
- Generate coupon dates **backward from maturity** by 12/freq months (default rule), producing a short front stub if needed. Support forward generation as an option.
- **End-of-month rule**: if maturity is the last day of a month, all coupon dates are month-ends (e.g. Feb 28/29 → Aug 31).
- **Business-day adjustment** (strategy): Unadjusted, Following, ModifiedFollowing, Preceding. Payment dates are adjusted; accrual dates stay unadjusted unless the term sheet says otherwise.
- Holiday calendar: pluggable; ship `WeekendsOnly` + `IndiaNSE` loaded from a pinned CSV in `data/` (no network calls).

## 3. Accrued interest & prices
- Accrued = (coupon_rate × face / freq) × DCF(last_coupon, settlement) / DCF(last_coupon, next_coupon) for ICMA; for other conventions use coupon_rate × face × DCF(last_coupon, settlement).
- **Ex-dividend / record date** support (Indian bonds have a record date): if settlement is in the ex-period, accrued is negative and the next coupon is excluded.
- Street-convention dirty price with yield y, frequency f, w = fraction of the current period remaining:
  `Dirty = Σ_k CF_k / (1 + y/f)^(k−1+w)`, k = 1..N remaining cash flows.
- Clean = Dirty − Accrued. Always report both, and state which is quoted.
- Zero-coupon and settlement-on-coupon-date must work (w = 1, accrued = 0).

## 4. Yield-to-maturity
- Solve Dirty(y) = target with **Newton–Raphson** using the analytic derivative; fall back to **Brent** on a bracket [−0.99·f, 10] if Newton leaves the bracket or fails to converge in 50 iterations.
- Tolerance 1e-12 on price. Raise `ConvergenceError` with diagnostics, never return NaN.
- Price is strictly decreasing and convex in y → the root is unique; assert that.

## 5. Risk & sensitivity ("price elasticity")
- Macaulay duration D = Σ t_k·PV_k / Dirty (t in years).
- Modified duration = D / (1 + y/f).
- DV01 = ModDur × Dirty × 0.0001 (per 100 face).
- Convexity = (1/Dirty) Σ t_k(t_k + 1/f)·PV_k / (1+y/f)^2.
- **Price elasticity w.r.t. yield**: E_y = (dP/P)/(dy/y) = −ModDur × y.
- Verify analytic values against central finite differences (bump 1bp) in tests.
- **Price elasticity of demand** (the PDF's wording): model investor demand Q(p) from a bid book (list of price/quantity bids from the sample data). Compute arc elasticity with the midpoint formula: E_d = (ΔQ/avg Q)/(ΔP/avg P). Also solve for the **clearing price/yield** of a primary issue given an issue size. Document this interpretation clearly in SUBMISSION.md.

## 6. Indian market (Yubi is an Indian debt marketplace — this is a differentiator)
Before implementing, **search the web and cite official sources** (RBI, SEBI, FIMMDA/FBIL, NSE) for:
- Government securities (G-Secs): coupon frequency and day count.
- Treasury bills: discount-yield convention.
- Corporate bonds: SEBI's uniform day-count and holiday conventions (interest date on a holiday, maturity date on a holiday).
Implement these as named presets (`IN_GSEC`, `IN_TBILL`, `IN_CORP_SEBI`) on top of the generic strategies. Put the source links in docstrings. If a fact cannot be verified, say so instead of guessing.

## Constraints
- No QuantLib in `src/` (test oracle only).
- No floating-point equality checks; use explicit tolerances, documented per test.
