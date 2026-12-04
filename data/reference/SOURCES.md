# Official Market Convention & Holiday Sources

Retrieved and verified on **2026-12-04**. Every preset and offline holiday calendar in `src/bondsmith/conventions/` and `data/reference/calendars/` traces to the exact references below. Items where the primary document text/PDF could not be retrieved or machine-read during verification are explicitly marked **UNVERIFIED**.

---

## 1. Indian Government Securities (`IN_GSEC`)

- **Document:** Reserve Bank of India, *Government Securities Market — Frequently Asked Questions* (Document ID: `FAQs.aspx?Id=711`, Sections `1.5`, `19`, `25`).
- **Exact URL:** `https://www.rbi.org.in/commonman/English/Scripts/FAQs.aspx?Id=711`
- **Retrieved:** `2026-12-04`
- **Quoted Rules (verbatim from `Id=711`):**
  - **Semi-annual frequency (`Q1.5`):** *"1.5 Dated G-Secs are securities which carry a fixed or floating coupon (interest rate) which is paid on the face value, on half-yearly basis."*
  - **Day count convention (`Q25`):** *"Bond market: The day count convention followed is 30/360, which means that irrespective of the actual number of days in a month, the number of days in a month is taken as 30 and the number of days in a year is taken as 360."*
  - **Holiday adjustment on coupons and maturity (`Q1.5`):** *"If the coupon payment date falls on a Sunday or any other holiday, the coupon payment is made on the next working day. However, if the maturity date falls on a Sunday or a holiday, the redemption proceeds are paid on the previous working day."*
  - **CCIL clearing (`Q19`):** *"The CCIL is the clearing agency for G-Secs. It acts as a Central Counter Party (CCP) for all transactions in G-Secs by interposing itself between two counterparties... All outright trades undertaken in the OTC market and on the NDS-OM platform are cleared through the CCIL."*
- **Partially Unverified Sub-items:**
  - `UNVERIFIED`: Specific RBI/PDO shut-period / record-date count (`Q17` text and T+1 secondary-market clearing rule beyond primary auction *"T+1 basis"* snippet in `Id=711`) could not be extracted verbatim as plain text from the FAQ HTML; `record_date_days = 1` and `settlement_days = 1` in `IN_GSEC` follow secondary market convention pending direct RBI Master Direction verification.

---

## 2. Indian Treasury Bills (`IN_TBILL`)

- **Document:** Reserve Bank of India, *Government Securities Market — Frequently Asked Questions* (Document ID: `FAQs.aspx?Id=711`, Sections `25`, `26`).
- **Exact URL:** `https://www.rbi.org.in/commonman/English/Scripts/FAQs.aspx?Id=711`
- **Retrieved:** `2026-12-04`
- **Quoted Rules (verbatim from `Id=711`):**
  - **Day count convention (`Q25`):** *"Money market: The day count convention followed is actual/365, which means that the actual number of days in a month is taken for number of days (numerator) whereas the number of days in a year is taken as 365 days. Hence, in the case of T-Bills, which are essentially money market instruments, money market convention is followed."*
- **Partially Unverified Sub-items:**
  - `UNVERIFIED`: `Q26` in `Id=711` states *"26. How is the yield of a T- Bill calculated? It is calculated as per the following formula"*, followed by an embedded image rather than HTML text, so the algebraic formula inside Q26 could not be read verbatim from the FAQ HTML. `src/bondsmith/pricing/tbill.py` implements the standard true money-market formula $P = FV / (1 + Y \cdot d / 365)$ and inverse $Y = ((FV - P)/P) \cdot (365/d)$ (plus secondary `discount_yield` mode).

---

## 3. Indian Corporate Bonds (`IN_CORP_SEBI`)

- **Document References:**
  - SEBI Circular No. `CIR/IMD/DF-1/122/2016` dated November 11, 2016 (*Clarification on aspects related to day count convention for debt securities issued under the SEBI (Issue and Listing of Debt Securities) Regulations, 2008*).
  - SEBI Master Circular No. `SEBI/HO/DDHS/PoD1/P/CIR/2024/54` (May 22, 2024) / updated Master Circular `SEBI/HO/DDHS/DDHS-PoD/P/CIR/2025/0000000137` (October 15, 2025) for issue and listing of Non-convertible Securities.
- **URL Checked:** `https://www.sebi.gov.in/sebi_data/attachdocs/nov-2016/1478857404419.pdf` (returned `HTTP 404` on `2026-12-04`).
- **Verification Status:** **UNVERIFIED (primary PDF unreachable — HTTP 404 during `2026-12-04` fetch)**.
- **Implemented Rules (corroborated via secondary search summaries of `CIR/IMD/DF-1/122/2016` and Master Circulars):**
  - Day count `Actual/Actual` (`ACT/ACT_ICMA` / `ACT/365L` where a period spanning Feb 29 uses a `366`-day denominator).
  - Coupon payments falling on a Sunday/holiday roll **Following** without shifting subsequent scheduled coupon dates or accruing extra holiday interest.
  - Maturity/redemption proceeds falling on a holiday roll **Preceding** (`maturity_bdc = "Preceding"` in `IN_CORP_SEBI` preset).

---

## 4. International Benchmark Standards (`US_TSY`, `EUROBOND`, ISDA / ICMA)

- **ISDA 2006 Definitions (`§4.16`) & ICMA Rule 251:** Primary copyrighted standards texts are paywalled (**UNVERIFIED primary PDF**); mathematical definitions are cross-checked differentially against **QuantLib `1.44`** (`tests/parity/test_quantlib_parity.py`) for `ACT/365F`, `ACT/360`, `30/360_US` (`BondBasis`), `30/360_US_SIA` (`USA`), `30E/360` (`EurobondBasis`), `ACT/ACT_ICMA` (`ActualActual.ISMA`), and `ACT/ACT_ISDA` (`ActualActual.ISDA`). `ACT/365L` (ISDA §4.16(d)) has no exact QuantLib 1.44 counterpart and is verified against the 50-digit `Decimal` oracle (`src/bondsmith/pricing/decimal_oracle.py`).

---

## 5. Offline Holiday Calendars (`data/reference/calendars/`)

### `in_nse.csv` (NSE Clearing Debt Segment — 2026)
- **Primary Circular Verified:** NSE Clearing Limited, **Download Ref No: `NCL/DS/71918`**, **Circular Ref No: `0399/2025`**, dated December 22, 2025 (*Sub: Debt Segment - Settlement Holidays for the Calendar Year 2026*).
  - **Exact URL:** `https://nsearchives.nseindia.com/content/circulars/DS71918.pdf`
  - **Retrieved:** `2026-12-04` (`214,138` bytes PDF read directly).
  - **Quoted Rule:** *"In pursuance of Regulation 6.2 of NSE Clearing Limited (Capital Market Regulations, 1997), the Settlement holidays for the calendar year 2026 are notified below:"* — followed by the **19 weekday settlement holidays** (`2026-01-26` through `2026-12-25`), plus Page 2 listing 4 weekend holidays (`2026-02-15` Sun, `2026-03-21` Sat, `2026-08-15` Sat, `2026-11-08` Sun).
- **Reconciliation Note on January 15, 2026 & Sunday Holidays:**
  - **NSE Circular Verified:** National Stock Exchange of India Ltd., **Download Ref No: `NSE/DS/72239`**, **Circular Ref No: `01/2026`**, dated January 09, 2026 (`https://nsearchives.nseindia.com/content/circulars/DS72239.pdf`, `79,999` bytes PDF read directly).
  - **Quoted Rule:** *"In partial modification to Exchange circular reference no. NSE/DS/71968 dated December 23, 2025, the Exchange hereby notifies Thursday, January 15, 2026 as a trading holiday for debt segment on account of Municipal Corporation Elections in Maharashtra."*
  - Because `NCL/DS/71918` notifies *Clearing/Settlement* holidays (19 weekday dates, excluding `2026-01-15`) whereas `NSE/DS/72239` notifies an exchange *trading* holiday for `2026-01-15` (a separate NCL clearing-settlement circular amending `NCL/DS/71918` was not directly verified — **UNVERIFIED**), `in_nse.csv` reconciles strictly to the 19 weekday settlement holidays of **`NCL/DS/71918`** for 2026 (removing `2026-01-15` and redundant weekend entry `2026-11-08`).
  - **2025 Entries:** Retained for 2025 coverage; primary 2025 `NCL/DS` PDF circular was not fetched (**UNVERIFIED**).

### `us_sifma.csv` (US Fixed-Income Full Closures — 2025–2026)
- **Primary Source Verified:** SIFMA US Holiday Schedule, `https://www.sifma.org/resources/general/holiday-schedule` (retrieved `2026-12-04`).
- **2026 Verified Rules:** 11 full fixed-income market closures for 2026 (`2026-01-01`, `2026-01-19`, `2026-02-16`, `2026-05-25`, `2026-06-19`, `2026-07-03`, `2026-09-07`, `2026-10-12`, `2026-11-11`, `2026-11-26`, `2026-12-25`). Good Friday (`2026-04-03`) is listed by SIFMA as an *Early Close (12:00 p.m. Eastern Time)*, not a full closure, so it is excluded.
- **2025 Entries:** Removed from the live 2026–2027 SIFMA HTML table during retrieval (**UNVERIFIED** against archived 2025 SIFMA page).

---

## 6. Synthetic Yield Curve Calibration Reference (for Phase 4 `src/bondsmith/sim/`)

- **Indicative Indian Sovereign Term-Structure Context:** Retrieved `2026-12-04` via web search across RBI DBIE / CCIL ZCYC / FBIL benchmark references (`https://www.rbi.org.in`, `https://www.ccilindia.com`, `https://www.fbil.org.in` — raw daily CSV matrices behind interactive portals **UNVERIFIED** in offline build; used strictly as illustrative calibration ranges):
  - **91D T-Bill:** `~5.85% – 6.11%`
  - **1Y G-Sec:** `~6.56% – 6.75%`
  - **5Y G-Sec:** `~7.11% – 7.18%`
  - **10Y Benchmark G-Sec:** `~7.28% – 7.35%`
  - **30Y Long G-Sec:** `~7.75% – 7.80%`
- Nelson-Siegel-Svensson parameters in `src/bondsmith/sim/nss_base.py` are clearly labelled **illustrative synthetic parameters** calibrated to sit inside this upward-sloping `~5.9%` to `~7.8%` sovereign yield corridor.
