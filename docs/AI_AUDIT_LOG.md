# AI Assistance Audit Log

**Tools used:** Google Antigravity (agent model: <fill in, e.g. Gemini 3 Pro / Claude>), Claude (planning and review). <add any others>

Record every real case where AI-generated code was wrong, as it happens. Do not invent entries.

---

## Entry 1 — <short title, e.g. "ACT/ACT ICMA accrued interest used ISDA year-split">
- **Date/time:**
- **File / function:** `src/bondsmith/...`
- **What the AI generated:** (1–2 lines, or a short code snippet)
- **How it was caught:** (which test failed, e.g. QuantLib parity test, max error 0.0137 per 100 on bonds crossing a leap year)
- **Root cause:** (the actual reasoning error)
- **Fix:** (what changed)
- **Regression test added:** `tests/...::test_name`
- **Commit:** `<short SHA>`
