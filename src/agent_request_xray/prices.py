"""Dated price snapshot (LiteLLM-derived). Never refreshed automatically; unknown models are unpriced, not $0."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib import resources
from typing import Any


@dataclass(frozen=True)
class Rates:
    input: float
    output: float
    cache_read: float
    cache_write: float


def load_snapshot() -> dict[str, Any]:
    folder = resources.files("agent_request_xray") / "prices"
    files = sorted(p.name for p in folder.iterdir() if p.name.endswith(".json"))
    data: dict[str, Any] = json.loads((folder / files[-1]).read_text(encoding="utf-8"))
    return data


_SUFFIX = re.compile(r"(-\d{8}|-v\d+:\d+|@\d+)$")


def lookup(model: str, snapshot: dict[str, Any] | None = None) -> Rates | None:
    models: dict[str, dict[str, float]] = (snapshot or load_snapshot())["models"]
    key = model.lower().split("/")[-1]
    for candidate in (key, _SUFFIX.sub("", key)):
        m = models.get(candidate)
        if m and "input" in m and "output" in m:
            inp = float(m["input"])
            return Rates(
                inp,
                float(m["output"]),
                float(m.get("cache_read", inp)),
                float(m.get("cache_write", inp)),
            )
    return None
