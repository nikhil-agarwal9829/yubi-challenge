---
name: submission-writer
description: Writes and checks README.md and SUBMISSION.md for the Yubi challenge in the mandatory 8-section template with an 800-word limit, including the mandatory AI Assistance Audit Log. Use when drafting, editing or word-counting the submission docs.
---

# Submission Writer

## Goal
Reviewers read SUBMISSION.md right before the live defense. It must be accurate, under 800 words, and only claim what the repo proves.

## SUBMISSION.md template (keep these headers exactly)
```
Submission Header: Problem 1 – High-Precision Bond Pricing Engine
Candidate Name: Ritul Kumar Dev
Institution & Roll Identifier: VIT Chennai | 23BRS1370
GitHub Repository Link: <URL>
Target Commit Hash: <SHA — filled in at freeze time>

## 1. Problem Definition
## 2. Solution Approach with Use Case   (user-facing step-by-step + decision trade-offs with rationale)
## 3. User Interface Design             (CLI + FastAPI endpoints + minimal web UI)
## 4. System Architecture & Technical Approach (math formulation, data structures, algorithms, why they fit)
## 5. Invariants, Concurrency & Edge Conditions
## 6. Empirical Benchmarks & Performance Metrics (table from benchmarks/results.json + environment)
## 7. Trade-Off Analysis & Scalability Limits (what breaks at 10x, how to fix it)
## 8. AI Assistance Audit Log (tools used + ≥1 real AI bug: what, how caught, root cause, fix)
```

## Instructions
- Pull numbers only from `benchmarks/results.json` and the parity report. Never invent.
- Section 8 comes from `docs/AI_AUDIT_LOG.md` — summarise the best 1–2 real entries; do not fabricate.
- Run `python scripts/wordcount.py SUBMISSION.md` (create it) and keep it ≤ 800 words, headers included.
- README.md: one-line pitch, architecture diagram (Mermaid), execution flow, `make run` first, then `make test`, `make bench`, API usage example, repo map, known limitations.

## Constraints
- No marketing words ("revolutionary", "blazing"). State facts with numbers.
- Keep the "price elasticity of demand" interpretation explicit and short.
