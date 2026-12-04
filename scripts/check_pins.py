"""Validate container image digests and GitHub Action commit SHA pins."""

from __future__ import annotations

import re
import sys
from pathlib import Path

SHA256_RE = re.compile(r"^sha256:([0-9a-f]+)$")
ACTION_SHA_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*@([0-9a-f]{40})$")
COPY_FROM_RE = re.compile(r"--from=([^\s]+)")


def _validate_image_ref(ref: str, source: str, line_no: int) -> list[str]:
    errors: list[str] = []
    if "@sha256:" not in ref:
        errors.append(f"{source}:{line_no}: external image '{ref}' is missing @sha256:<digest>")
        return errors
    _, digest_part = ref.split("@", 1)
    match = SHA256_RE.match(digest_part)
    if not match or len(match.group(1)) != 64:
        hex_len = len(match.group(1)) if match else 0
        errors.append(
            f"{source}:{line_no}: image '{ref}' has invalid sha256 digest length "
            f"({hex_len} hex chars, expected 64)"
        )
    return errors


def check_dockerfile(dockerfile_path: Path) -> list[str]:
    """Validate Dockerfile has no unpinned syntax directives, images, or bad digests."""
    errors: list[str] = []
    stages: set[str] = set()
    lines = dockerfile_path.read_text(encoding="utf-8").splitlines()

    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if stripped.lower().startswith("# syntax="):
            errors.append(
                f"{dockerfile_path}:{line_no}: unpinned '# syntax=' directive is forbidden"
            )
            continue
        if not stripped or stripped.startswith("#"):
            continue

        upper = stripped.upper()
        if upper.startswith("FROM "):
            tokens = stripped.split()
            image_ref = tokens[1]
            if len(tokens) >= 4 and tokens[2].upper() == "AS":
                stages.add(tokens[3])
            if image_ref not in stages:
                errors.extend(_validate_image_ref(image_ref, str(dockerfile_path), line_no))
        elif upper.startswith("COPY "):
            m = COPY_FROM_RE.search(stripped)
            if m:
                src = m.group(1)
                if src not in stages:
                    errors.extend(_validate_image_ref(src, str(dockerfile_path), line_no))

    return errors


def check_workflow(workflow_path: Path) -> list[str]:
    """Validate GitHub Actions workflow pins all uses: to 40-char SHAs and image digests."""
    errors: list[str] = []
    lines = workflow_path.read_text(encoding="utf-8").splitlines()

    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if stripped.startswith("- uses:") or stripped.startswith("uses:"):
            rhs = stripped.split("uses:", 1)[1].strip()
            ref = rhs.split("#", 1)[0].strip().strip("\"'")
            if not ref.startswith("./") and not ACTION_SHA_RE.match(ref):
                errors.append(
                    f"{workflow_path}:{line_no}: action '{ref}' must be pinned to a 40-char SHA"
                )
        elif stripped.startswith("image:"):
            rhs = stripped.split("image:", 1)[1].strip()
            ref = rhs.split("#", 1)[0].strip().strip("\"'")
            errors.extend(_validate_image_ref(ref, str(workflow_path), line_no))

        for m in re.finditer(r"sha256:([0-9a-fA-F]+)", stripped):
            if len(m.group(1)) != 64:
                errors.append(
                    f"{workflow_path}:{line_no}: sha256 digest has {len(m.group(1))} chars "
                    "(expected 64)"
                )

    return errors


def check_repo_pins(repo_root: Path) -> list[str]:
    """Run pin validation across Dockerfile and all .github/workflows/*.yml files."""
    errors: list[str] = []
    dockerfile = repo_root / "Dockerfile"
    if not dockerfile.is_file():
        errors.append(f"Missing Dockerfile at {dockerfile}")
    else:
        errors.extend(check_dockerfile(dockerfile))

    workflows_dir = repo_root / ".github" / "workflows"
    for wf in sorted(workflows_dir.glob("*.y*ml")):
        errors.extend(check_workflow(wf))
    return errors


def main() -> int:
    """CLI entrypoint for pin verification."""
    repo_root = Path(__file__).resolve().parents[1]
    errors = check_repo_pins(repo_root)
    if errors:
        for err in errors:
            print(f"PIN ERROR: {err}", file=sys.stderr)
        return 1
    print("Pin check passed: all container digests (64 hex) and GitHub Action SHAs (40 hex) valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
