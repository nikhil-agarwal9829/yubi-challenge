# AI Assistance Audit Log

**Tools used:** Google Antigravity (Gemini 4 Hydrogen High).

Record every real case where AI-generated code was wrong, as it happens. Do not invent entries.

---

## Entry 1 — Malformed 71-char `uv` SHA-256 digest in `Dockerfile` and `docs/PINNING.md`
- **Date/time:** 2026-12-04 15:24 IST
- **File / function:** `Dockerfile` (`COPY --from=ghcr.io/astral-sh/uv:...`) and `docs/PINNING.md`
- **What the AI generated:** `ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb` (71 hex chars, duplicating `96583cc`), alongside `# syntax=docker/dockerfile:1`.
- **How it was caught:** Evaluator Simulation CI (`evaluator-run` and `plain-docker-oneliner` jobs) failed in ~9 s on `docker build` with an invalid reference error; verified against the GHCR manifest digest.
- **Root cause:** LLM transcription error when reproducing a 64-char opaque SHA-256 hash (`96583cc` duplicated), combined with no automated validator checking digest lengths or unpinned `# syntax=` / `uses:` references before pushing.
- **Fix:** Replaced with the exact 64-char digest `sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb`, deleted `# syntax=docker/dockerfile:1`, pinned all GitHub Actions `uses:` to 40-char commit SHAs (`node24` releases), and added `scripts/check_pins.py` as the first step in CI and evaluator workflows.
- **Regression test added:** `tests/unit/test_check_pins.py::test_repo_pins_valid` and `tests/unit/test_check_pins.py::test_check_pins_rejects_bad_digest_length`
- **Commit:** Introduced in `29f92d6`; fixed in the pin-guard follow-up commit
