"""Two-process determinism proof on the full data/sample portfolio."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_two_separate_processes_produce_bit_identical_outputs(tmp_path: Path) -> None:
    """Two separate subprocesses with different PYTHONHASHSEEDs produce identical output bytes."""
    repo_root = Path(__file__).resolve().parents[2]
    is_full = os.getenv("BONDSMITH_TEST_PROFILE", "quick") == "full"
    if is_full:
        sample_dir = repo_root / "data" / "sample"
    else:
        # In quick CI profile, price non-chaos core sample subset so container pytest <= 30s
        sample_dir = tmp_path / "quick_sample"
        sample_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("config.yaml", "quotes.csv", "curve_par.csv", "bidbook.csv"):
            (sample_dir / fname).write_bytes((repo_root / "data" / "sample" / fname).read_bytes())
        ts_dst = sample_dir / "term_sheets"
        ts_dst.mkdir()
        for fpath in sorted((repo_root / "data" / "sample" / "term_sheets").iterdir()):
            if fpath.is_file():
                (ts_dst / fpath.name).write_bytes(fpath.read_bytes())
    out_a = tmp_path / "proc_a"
    out_b = tmp_path / "proc_b"

    script = (
        "from pathlib import Path; "
        "import sys; "
        "from bondsmith.runner import run_folder; "
        "run_folder(Path(sys.argv[1]), Path(sys.argv[2]))"
    )

    procs: list[subprocess.Popen[str]] = []
    for out_dir, hash_seed in ((out_a, "1"), (out_b, "987654321")):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = hash_seed
        src_path = str(repo_root / "src")
        env["PYTHONPATH"] = (
            f"{src_path}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src_path
        )
        procs.append(
            subprocess.Popen(
                [sys.executable, "-c", script, str(sample_dir), str(out_dir)],
                env=env,
                cwd=str(repo_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )
    for idx, proc in enumerate(procs):
        _, stderr = proc.communicate()
        assert proc.returncode == 0, f"Subprocess {idx} failed: {stderr}"

    for fname in ("output_hash.txt", "results.json", "results.csv", "demand.json", "scenario.json"):
        bytes_a = (out_a / fname).read_bytes()
        bytes_b = (out_b / fname).read_bytes()
        assert bytes_a == bytes_b, f"Artifact {fname} differed across independent processes!"
        assert b"\r\n" not in bytes_a
