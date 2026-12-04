"""CLI script to execute Bondsmith performance benchmarks and emit results.json / RESULTS.md."""

from __future__ import annotations

import argparse
from pathlib import Path

from bondsmith.benchmark import run_benchmark_suite


def main(argv: list[str] | None = None) -> int:
    """Run Bondsmith benchmarks and write benchmarks/results.json and benchmarks/RESULTS.md."""
    parser = argparse.ArgumentParser(description="Run Bondsmith performance benchmarks.")
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Run quick 10k-bond subset suitable for `make run`.",
    )
    parser.add_argument(
        "--max-n",
        type=int,
        default=1_000_000,
        help="Maximum bond count for scale sweep (default: 1,000,000; CI passes 100,000).",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=5,
        help="Minimum number of repeated timings per measurement (default: 5).",
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        default=Path("benchmarks/results.json"),
        help="Destination JSON report path.",
    )
    parser.add_argument(
        "--out-md",
        type=Path,
        default=Path("benchmarks/RESULTS.md"),
        help="Destination Markdown report path.",
    )
    args = parser.parse_args(argv)

    run_benchmark_suite(
        quick=args.quick,
        max_n=args.max_n,
        repeats=args.repeats,
        out_json=args.out_json,
        out_md=args.out_md,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
