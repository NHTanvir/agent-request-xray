"""Drop credentials before anything is written."""

from __future__ import annotations

from collections.abc import Mapping

SENSITIVE = {
    "authorization",
    "proxy-authorization",
    "x-api-key",
    "api-key",
    "openai-organization",
    "cookie",
    "set-cookie",
    "x-goog-api-key",
}


def clean_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in SENSITIVE}
