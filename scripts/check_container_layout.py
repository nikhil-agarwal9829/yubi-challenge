"""Run the quick test suite inside a staging dir containing ONLY Dockerfile-copied paths."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def parse_copied_host_paths(dockerfile_path: Path) -> list[str]:
    """Extract host-side source paths from Dockerfile COPY instructions (excluding --from=)."""
    copied: list[str] = []
    lines = dockerfile_path.read_text(encoding="utf-8").splitlines()
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.upper().startswith("COPY "):
            continue
        tokens = shlex.split(stripped)[1:]
        if any(tok.startswith("--from=") for tok in tokens):
            continue
        positional = [tok for tok in tokens if not tok.startswith("--")]
        if len(positional) >= 2:
            copied.extend(positional[:-1])
    # Preserve deterministic order while deduplicating
    return list(dict.fromkeys(copied))


def main() -> int:
    """Copy only Dockerfile-copied paths to a temp dir and run quick pytest there."""
    repo_root = Path(__file__).resolve().parents[1]
    dockerfile = repo_root / "Dockerfile"
    paths = parse_copied_host_paths(dockerfile)
    if not paths:
        print("ERROR: No host COPY paths parsed from Dockerfile", file=sys.stderr)
        return 1

    print(f"Staging container-copied subset ({len(paths)} entries): {paths}")
    with tempfile.TemporaryDirectory(prefix="bondsmith_container_subset_") as tmp:
        stage_dir = Path(tmp)
        for rel in paths:
            src_path = repo_root / rel
            dst_path = stage_dir / rel
            if not src_path.exists():
                print(f"ERROR: Dockerfile COPY source missing: {src_path}", file=sys.stderr)
                return 1
            if src_path.is_dir():
                shutil.copytree(src_path, dst_path)
            else:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dst_path)

        env = dict(os.environ)
        env["BONDSMITH_TEST_PROFILE"] = "quick"
        env["PYTHONPATH"] = str(stage_dir / "src")
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=stage_dir,
            env=env,
            check=False,
        )
        return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
