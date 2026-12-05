"""UI static asset smoke tests, SHA-256 vendor verification, and zero-external-URL guard."""

from __future__ import annotations

import hashlib
import re

from fastapi.testclient import TestClient

from bondsmith.api.app import WEB_DIR, create_app

_VENDOR_SHA_RE = re.compile(r"\|\s*`([^`]+)`\s*\|\s*[^|]+\|\s*[^|]+\|\s*`([0-9a-f]{64})`\s*\|")
_EXTERNAL_URL_RE = re.compile(r"https?://", re.IGNORECASE)


def test_ui_index_and_vendored_assets_return_200() -> None:
    """Every Web UI HTML, CSS, JS, and vendored asset route serves HTTP 200 locally."""
    client = TestClient(create_app())
    routes = (
        "/",
        "/styles.css",
        "/app.js",
        "/vendor/fonts.css",
        "/vendor/alpine.min.js",
        "/vendor/chart.umd.min.js",
        "/vendor/fonts/inter-400.woff2",
        "/vendor/fonts/inter-500.woff2",
        "/vendor/fonts/inter-600.woff2",
        "/vendor/fonts/jetbrains-mono-400.woff2",
    )
    for route in routes:
        resp = client.get(route)
        assert resp.status_code == 200, f"Static route {route} returned {resp.status_code}"
        assert len(resp.content) > 0


def test_web_assets_contain_zero_external_urls() -> None:
    """Guard against accidental CDN links in first-party HTML/CSS/JS and vendor/fonts.css."""
    assert WEB_DIR.is_dir()
    offenders: list[str] = []
    for path in sorted(WEB_DIR.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".html", ".css", ".js"}:
            continue
        rel = path.relative_to(WEB_DIR).as_posix()
        # Minified third-party bundles contain license/error documentation URLs only
        if rel in {"vendor/alpine.min.js", "vendor/chart.umd.min.js"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "sourceMappingURL=http" in text:
                offenders.append(rel)
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if _EXTERNAL_URL_RE.search(text):
            offenders.append(rel)
    assert not offenders, f"External http(s):// references forbidden in offline UI: {offenders}"


def test_vendored_asset_sha256_checksums_match_versions_md() -> None:
    """Every SHA-256 recorded in web/vendor/VERSIONS.md matches the vendored file on disk."""
    vendor_dir = WEB_DIR / "vendor"
    versions_md = vendor_dir / "VERSIONS.md"
    assert versions_md.is_file()
    entries = _VENDOR_SHA_RE.findall(versions_md.read_text(encoding="utf-8"))
    assert len(entries) >= 6
    for rel_path, expected_sha in entries:
        target = vendor_dir / rel_path
        assert target.is_file(), f"Missing vendored asset {target}"
        actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"Checksum mismatch for {rel_path}"
