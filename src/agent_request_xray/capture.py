"""Turn one proxied exchange into a stored request record. Any failure here is swallowed by the proxy."""

from __future__ import annotations

import json
from typing import Any

from . import wire_anthropic, wire_responses
from .proxy import Exchange
from .redact import clean_headers
from .store import Run, canonical

BASE_KEYS_SKIPPED = {"tools", "system", "messages", "input", "instructions"}


def kind_of(path: str) -> str | None:
    clean = path.split("?")[0]
    if clean.endswith("/count_tokens"):
        return None
    if clean.endswith("/v1/messages"):
        return "anthropic"
    if clean.endswith("/responses"):
        return "responses"
    return None


def record(run: Run, ex: Exchange) -> None:
    kind = kind_of(ex.path)
    if kind is None or ex.method != "POST":
        return
    try:
        body: dict[str, Any] = json.loads(ex.request_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return
    wire = wire_anthropic if kind == "anthropic" else wire_responses
    parts = wire.split_request(body)
    refs = [
        {
            "category": p.category,
            "group": p.group,
            "block": run.put_block(p.content),
            "size": len(canonical(p.content)),
        }
        for p in parts
    ]
    usage, called, model = wire.read_response(ex.response_body.decode("utf-8", "replace"))
    run.append(
        {
            "at": _iso(ex.started),
            "provider": kind,
            "model": str(body.get("model") or model),
            "status": ex.status,
            "ms": int((ex.ended - ex.started) * 1000),
            "usage": usage,
            "called": called,
            "base": {k: v for k, v in body.items() if k not in BASE_KEYS_SKIPPED},
            "refs": refs,
            "headers": clean_headers(ex.request_headers),
        }
    )


def _iso(ts: float) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")
