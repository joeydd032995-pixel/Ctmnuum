"""Redact attributes v1.2 prohibits in traces, logs, and metrics.

The prohibited names are [V12] from the Observability section of the v1.2 report.
Matching is case-insensitive and also treats snake_case aliases as the same key,
because exporters and SDKs routinely rewrite spaces.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# [V12] prohibited trace attributes
PROHIBITED_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "raw prompts",
        "raw source bodies",
        "full personal data",
        "credentials",
        "access tokens",
        "api keys",
        "private connector payloads",
    }
)


def _normalize(key: str) -> str:
    return " ".join(key.replace("_", " ").replace("-", " ").lower().split())


def is_prohibited(key: str) -> bool:
    return _normalize(key) in PROHIBITED_ATTRIBUTES


def redact_attributes(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy with prohibited keys and their values removed."""

    return {key: value for key, value in attributes.items() if not is_prohibited(key)}
