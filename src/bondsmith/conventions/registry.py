"""Generic typed plugin registry for conventions, calendars, and presets."""

from __future__ import annotations

from collections.abc import Callable
from typing import Generic, TypeVar

from bondsmith.domain.errors import ConventionError

T = TypeVar("T")


class Registry(Generic[T]):
    """Deterministic named registry supporting decorator-based plugin registration."""

    def __init__(self, kind: str) -> None:
        self._kind = kind
        self._items: dict[str, T] = {}

    def register(self, key: str, value: T | None = None) -> Callable[[T], T] | T:
        """Register an item under `key` (works as direct call or @registry.register(key))."""
        norm_key = key.strip()
        if value is not None:
            self._items[norm_key] = value
            return value

        def _decorator(obj: T) -> T:
            self._items[norm_key] = obj
            return obj

        return _decorator

    def get(self, key: str) -> T:
        """Look up registered plugin by key or raise ConventionError."""
        if key in self._items:
            return self._items[key]
        # Case-insensitive fallback lookup
        lower = key.strip().lower()
        for k, v in self._items.items():
            if k.lower() == lower:
                return v
        raise ConventionError(f"Unknown {self._kind} convention: {key!r}")

    def keys(self) -> tuple[str, ...]:
        """Return sorted registered keys."""
        return tuple(sorted(self._items.keys()))

    def all_items(self) -> dict[str, T]:
        """Return shallow copy of registered items."""
        return dict(self._items)
