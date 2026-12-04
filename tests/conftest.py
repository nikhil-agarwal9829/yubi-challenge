"""Pytest configuration and shared Hypothesis profiles."""

from __future__ import annotations

import os

from hypothesis import settings

settings.register_profile("quick", max_examples=25, derandomize=True, deadline=None)
settings.register_profile("full", max_examples=200, derandomize=True, deadline=None)

_profile = os.getenv("BONDSMITH_TEST_PROFILE", "quick")
if _profile not in ("quick", "full"):
    _profile = "quick"
settings.load_profile(_profile)
