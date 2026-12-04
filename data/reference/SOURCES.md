# Official Market Convention & Holiday Sources

Retrieved and verified on **2026-12-04**. Every preset and calendar in `src/bondsmith/conventions/` and `data/reference/calendars/` cites the rules below.

---

## 1. Indian Government Securities (`IN_GSEC`)
- **Authorities:** Reserve Bank of India (RBI) & Fixed Income Money Market and Derivatives Association of India (FIMMDA)
- **Sources:**
  - RBI Government Securities Market / FAQs & Master Directions (`https://www.rbi.org.in`)
  - FIMMDA Handbook of Market Practices (`https://www.fimmda.org`)
- **Verified Rules:**
  - **Day Count:** `30/360` (Bond Basis; every month treated as 30 days, full year 360 days, regular semi-annual period = 180/360).
  - **Coupon Frequency:** Semi-annual (`frequency = 2`).
  - **Settlement Cycle:** `T+1` (`settlement_days = 1`) via CCIL / NDS-OM.
  - **Shut Period / Record Date:** Typically `1` working day prior to coupon/redemption for SGL/CSGL dematerialized G-Secs (`record_date_days = 1`).
  - **Holiday Convention:** Coupon dates falling on a Sunday/public holiday roll to the **Following** business day; maturity/redemption dates falling on a holiday are paid on the **Preceding** business day under FIMMDA/RBI redemption settlement practice (configurable via `maturity_bdc = "Preceding"` while regular coupon `business_day_convention = "Following"`).
  - *Note on RBI Floating Rate Savings Bonds (FRSB):* Retail FRSB circulars shift maturity to Following; dated Government of India Securities cleared on CCIL/FIMMDA follow Preceding on maturity to avoid post-maturity interest loss. Both behaviors are supported via `maturity_bdc`.

## 2. Indian Treasury Bills (`IN_TBILL`)
- **Authorities:** RBI, FIMMDA, and Clearing Corporation of India Ltd. (CCIL)
- **Sources:**
  - RBI Treasury Bills (`91-day`, `182-day`, `364-day`) issuance & NDS-OM / CCIL trading conventions (`https://www.rbi.org.in`, `https://www.ccilindia.com`, `https://www.fimmda.org`)
- **Verified Rules:**
  - **Structure:** Zero-coupon short-term discount securities (`coupon_type = "tbill_discount"`, `frequency = 0`, `coupon_rate = 0.0`).
  - **Day Count:** `ACT/365F` (actual remaining days $d$ divided by fixed `365` days regardless of leap year).
  - **True Money-Market Yield-to-Price Formula:**
    $$P = \frac{FV}{1 + Y \cdot \frac{d}{365}}$$
    and inverse Price-to-Yield:
    $$Y = \left(\frac{FV - P}{P}\right) \cdot \frac{365}{d}$$
  - **Primary Bank Discount Yield Formula (also supported in `pricing/tbill.py`):**
    $$Y_{\text{disc}} = \left(\frac{FV - P}{FV}\right) \cdot \frac{365}{d}$$

## 3. Indian Corporate Bonds (`IN_CORP_SEBI`)
- **Authority:** Securities and Exchange Board of India (SEBI)
- **Sources:**
  - SEBI Circular No. `CIR/IMD/DF-1/122/2016` (November 11, 2016) and SEBI Master Circular for Non-Convertible Securities (`https://www.sebi.gov.in`)
- **Verified Rules:**
  - **Day Count:** `Actual/Actual` (`ACT/ACT_ICMA` / `ACT/365L` leap-year 366 denominator when February 29 falls within the annual/coupon period).
  - **Coupon Holiday Rule:** If an interest payment date falls on a Sunday or public/national holiday, payment is made on the **Following** working day, while interest calculation stops on the original scheduled due date and subsequent coupon dates remain unchanged.
  - **Maturity / Redemption Holiday Rule:** If the final maturity/redemption date falls on a Sunday or holiday, redemption proceeds must be paid on the **Preceding** working day (`maturity_bdc = "Preceding"`).

## 4. International Benchmark Standards
- **ISDA 2006 Definitions (§4.16):** `30/360 US` (`§4.16(f)`), `30E/360` (`§4.16(g)`), `ACT/ACT ISDA` (`§4.16(b)`), `ACT/365F` (`§4.16(d)`), `ACT/360` (`§4.16(e)`).
- **ICMA Rule 251 (formerly ISMA):** `ACT/ACT ICMA` (`ActualActual(ISMA)`), using notional reference periods for short and long stubs.
- **US Treasury (`US_TSY`):** Semi-annual, `ACT/ACT ICMA`, `Following`, `US_SIFMA`, `T+1`.
- **Eurobond (`EUROBOND`):** Annual, `30E/360`, `ModifiedFollowing`, `WeekendsOnly`, `T+2`.

## 5. Offline Holiday Calendars (`data/reference/calendars/`)
- **`in_nse.csv`:** NSE India Clearing & Settlement Holidays for 2025 and 2026 (from NSE Clearing circulars, `https://www.nseclearing.in` / `https://www.nseindia.com`, retrieved 2026-12-04).
- **`us_sifma.csv`:** SIFMA US Bond Market full-closure holidays for 2025 and 2026 (from SIFMA Holiday Recommendations, `https://www.sifma.org`, retrieved 2026-12-04). Early-close days are not full settlement closures and are excluded from full holiday closure dates.
