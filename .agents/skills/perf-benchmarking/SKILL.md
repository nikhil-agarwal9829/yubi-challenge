---
name: perf-benchmarking
description: Builds reproducible performance benchmarks for the Bondsmith engine — scalar vs NumPy-vectorised vs Numba batch pricing, latency percentiles, throughput, YTM solver iteration counts, and the 10x scale bottleneck analysis. Use when optimising code or producing any performance number for README.md or SUBMISSION.md.
---

# Performance Benchmarking

## Goal
"Performance Optimization & Quantitative Depth" is 20% of the marks. Every number must be reproducible with one command and stated with its environment.

## Instructions
1. Three execution backends behind one interface (`PricingBackend` strategy): `scalar` (pure Python, readable reference), `numpy` (vectorised batch), `numba` (`@njit(cache=True)` kernel for discounting and the Newton YTM loop). All three must give identical results (tested).
2. Precompute the cash-flow schedule and DCFs once per bond (the schedule is the expensive date math). Price/yield/risk on many yields reuses it → explain this design choice in the write-up.
3. `benchmarks/run_benchmarks.py` (seeded synthetic bond universe of 1k, 10k, 100k bonds):
   - Throughput (bonds/sec) for price, YTM and full risk, per backend.
   - Single-bond latency p50 / p95 / p99 (use `time.perf_counter_ns`, warm-up runs, ≥ 1,000 repetitions).
   - YTM solver: mean/max Newton iterations, Brent fallback rate.
   - Memory peak (`tracemalloc`).
   - Write results to `benchmarks/results.json` plus a markdown table to `benchmarks/RESULTS.md`, including CPU model, cores, Python/NumPy/Numba versions and the Docker vs host flag.
4. `make bench` runs it. `make run` runs a **quick** version (10k bonds) so the 3-minute limit holds.
5. 10x scale analysis: measure 100k → 1M bonds, identify the bottleneck (schedule generation in Python? memory?), and write the remediation (cache schedules by term-sheet hash, process pool sharding, Arrow columnar input, Rust/C++ kernel via PyO3 as next step).

## Constraints
- No numbers in docs that are not in `results.json`.
- Report the speedup relative to the scalar baseline, not absolute times only.
