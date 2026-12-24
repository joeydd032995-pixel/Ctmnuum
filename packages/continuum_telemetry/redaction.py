"""Redact attributes v1.2 prohibits in traces, logs, and metrics.

The prohibited names are [V12] from the Observability section of the v1.2 report.
Matching is case-insensitive and also treats snake_case, hyphen, dotted, and
camelCase aliases as the same key, because exporters and SDKs routinely rewrite
spaces.

Singular forms, credential/personal-data carriers, nested mappings, and
suffixed keys such as ``apiKey``, ``db.password``, and ``user.email`` are
[DERIVED] from those v1.2 categories so the G2 gate is not limited to the
report's plural phrases.
"""

from __future__ import annotations

import re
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
        "gen ai input messages",
        "raw source body",
        "raw source bodies",
        "full personal data",
        "personal data",
        "email",
        "phone",
        "ssn",
        "credential",
        "credentials",
        "password",
        "passwd",
        "authorization",
        "cookie",
        "secret",
        "client secret",
        "token",
        "refresh token",
        "access token",
        "access tokens",
        "api key",
        "api keys",
        "private connector payload",
        "private connector payloads",
    }
)

_CAMEL = re.compile(r"([a-z0-9])([A-Z])")


def _normalize(key: str) -> str:
    spaced = _CAMEL.sub(r"\1 \2", key)
    return " ".join(spaced.replace("_", " ").replace("-", " ").replace(".", " ").lower().split())


def is_prohibited(key: str) -> bool:
    normalized = _normalize(key)
    if normalized in PROHIBITED_ATTRIBUTES or normalized in PROHIBITED_ALIASES:
        return True
    return any(
        normalized.endswith(f" {alias}") for alias in PROHIBITED_ATTRIBUTES | PROHIBITED_ALIASES
    )


def _redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return redact_attributes(value)
    return value


def redact_attributes(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy with prohibited keys removed and nested mappings redacted."""

    cleaned: dict[str, Any] = {}
    for key, value in attributes.items():
        if is_prohibited(key):
            continue
        cleaned[key] = _redact_value(value)
    return cleaned


def redact_log_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Redact a log record with the same prohibited-attribute rules as traces."""

    return redact_attributes(record)
