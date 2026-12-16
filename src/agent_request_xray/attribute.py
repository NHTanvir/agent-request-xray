"""Turn parts + the provider's own usage into tokens and dollars per category."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .prices import Rates


@dataclass
class Row:
    category: str
    tokens: int
    usd: float
    fresh: float
    cache_read: float
    cache_write: float
    method: str


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def attribute(
    refs: list[dict[str, Any]],
    usage: dict[str, int],
    rates: Rates | None,
    group_tokens: dict[str, float] | None = None,
) -> list[Row]:
    """Calibrated split: input tokens are shared out by size, so the rows sum to the real usage.

    The cache is read from the start of the prompt: the first `cache_read` tokens are cache reads,
    the next `cache_write` tokens are cache writes, the rest are fresh. Without a price, usd is 0.
    """
    total_in = usage.get("input", 0) + usage.get("cache_read", 0) + usage.get("cache_write", 0)
    sizes = [float(r["size"]) for r in refs]
    weights = sizes
    method = "approx"
    if group_tokens:
        method = "exact-group"
        group_size: dict[str, float] = {}
        for r in refs:
            group_size[r["group"]] = group_size.get(r["group"], 0.0) + float(r["size"])
        weights = [group_tokens.get(r["group"], 0.0) * float(r["size"]) / (group_size[r["group"]] or 1.0) for r in refs]
    wsum = sum(weights)
    rows: dict[str, Row] = {}
    cr, cw = usage.get("cache_read", 0), usage.get("cache_write", 0)
    if wsum > 0 and total_in > 0:
        pos = 0.0
        for r, w in zip(refs, weights, strict=True):
            tok = w / wsum * total_in
            read = _overlap(pos, pos + tok, 0, cr)
            write = _overlap(pos, pos + tok, cr, cr + cw)
            fresh = tok - read - write
            pos += tok
            row = rows.setdefault(r["category"], Row(r["category"], 0, 0.0, 0, 0, 0, method))
            row.tokens += 0
            row.fresh += fresh
            row.cache_read += read
            row.cache_write += write
        for row in rows.values():
            row.tokens = round(row.fresh + row.cache_read + row.cache_write)
            if rates:
                row.usd = (
                    row.fresh * rates.input + row.cache_read * rates.cache_read + row.cache_write * rates.cache_write
                )
        fix = total_in - sum(r.tokens for r in rows.values())
        if rows and fix:
            max(rows.values(), key=lambda r: r.tokens).tokens += fix
    out = usage.get("output", 0)
    if out:
        rows["output"] = Row("output", out, out * rates.output if rates else 0.0, 0, 0, 0, "exact")
    return sorted(rows.values(), key=lambda r: (-r.tokens, r.category))


Counter = Callable[[dict[str, Any]], int]


def rebuild_body(rec: dict[str, Any], get_block: Callable[[str], Any]) -> dict[str, Any]:
    """The Anthropic request body again, from stored refs."""
    body: dict[str, Any] = dict(rec.get("base") or {})
    tools: list[Any] = []
    messages: dict[int, dict[str, Any]] = {}
    for ref in rec["refs"]:
        content = get_block(ref["block"])
        if ref["group"] == "tools":
            tools += content
        elif ref["group"] == "system":
            body["system"] = content
        else:
            m = messages.setdefault(content["msg"], {"role": content["role"], "content": []})
            m["content"].append(content["content"])
    if tools:
        body["tools"] = tools
    body["messages"] = [messages[k] for k in sorted(messages)]
    return body


def exact_groups(body: dict[str, Any], count: Counter) -> dict[str, float]:
    """count_tokens differencing: tools, system and messages measured by removing each in turn."""
    full = count(body)
    no_tools = count({k: v for k, v in body.items() if k not in ("tools", "tool_choice")})
    no_system = count({k: v for k, v in body.items() if k != "system"})
    base = count({"model": body.get("model"), "messages": [{"role": "user", "content": "."}]})
    tools = max(0, full - no_tools)
    system = max(0, full - no_system)
    return {"tools": tools, "system": system, "messages": max(0, full - tools - system - base)}
