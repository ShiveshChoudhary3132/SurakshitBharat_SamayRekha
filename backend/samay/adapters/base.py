"""Adapter contract. An adapter turns one exhibit into Events, each with a SourceRef.

Adapters are registered in samay.adapters.REGISTRY. Deleting an adapter module and its
registry line removes only that adapter's events; nothing else depends on it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator, Protocol

from samay.model import Event


class Adapter(Protocol):
    name: str
    version: str

    def sniff(self, path: Path, head: str) -> bool:
        """Cheap check: does this adapter understand the file? `head` = first ~4 KB as text."""

    def parse(self, path: Path, *, source_id: int, case_id: str) -> Iterator[Event]:
        ...


def read_lines(path: Path) -> list[str]:
    """Lines exactly as in the file (1-based index = list index + 1), newline stripped."""
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def row_locator(first: int, last: int | None = None) -> str:
    return f"row:{first}" if last is None or last == first else f"rows:{first}-{last}"


def parse_row_locator(locator: str) -> tuple[int, int] | None:
    if locator.startswith("row:"):
        n = int(locator[4:])
        return n, n
    if locator.startswith("rows:"):
        a, b = locator[5:].split("-")
        return int(a), int(b)
    return None
