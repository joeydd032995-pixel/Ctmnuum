"""Redact attributes v1.2 prohibits in traces, logs, and metrics.

The prohibited names are [V12] from the Observability section of the v1.2 report.
Matching is case-insensitive and also treats snake_case, hyphen, and dotted
aliases as the same key, because exporters and SDKs routinely rewrite spaces.

Singular forms and credential/personal-data carriers such as ``api_key``,
``password``, ``Authorization``, ``gen_ai.prompt``, and ``email`` are [DERIVED]
from those v1.2 categories so the G2 gate is not limited to the report's
plural phrases.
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

# [DERIVED: FND-OTEL-G2] aliases of the v1.2 categories
PROHIBITED_ALIASES: frozenset[str] = frozenset(
    {
        "raw prompt",
        "raw prompts",
        "gen ai prompt",
        "raw source body",
        "raw source bodies",
        "full personal data",
        "personal data",
        "email",
        "credential",
        "credentials",
        "password",
        "authorization",
        "access token",
        "access tokens",
        "api key",
        "api keys",
        "private connector payload",
        "private connector payloads",
    }
)


def _normalize(key: str) -> str:
    return " ".join(key.replace("_", " ").replace("-", " ").replace(".", " ").lower().split())


def is_prohibited(key: str) -> bool:
    normalized = _normalize(key)
    return normalized in PROHIBITED_ATTRIBUTES or normalized in PROHIBITED_ALIASES


def redact_attributes(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy with prohibited keys and their values removed."""

    return {key: value for key, value in attributes.items() if not is_prohibited(key)}


def redact_log_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Redact a log record with the same prohibited-attribute rules as traces."""

    return redact_attributes(record)
