"""Terminal tables and a static HTML report (CSP meta tag, everything escaped, no server)."""

from __future__ import annotations

import html
from typing import Any

from .attribute import Row


def table(headers: list[str], rows: list[list[str]]) -> str:
    cols = [headers, *rows]
    w = [max(len(r[i]) for r in cols) for i in range(len(headers))]

    def line(r: list[str]) -> str:
        return "  ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r))

    return "\n".join([line(headers), line(["-" * x for x in w]), *[line(r) for r in rows]])


def usd(v: float) -> str:
    return f"${v:.4f}" if v < 1 else f"${v:.2f}"


def rows_table(rows: list[Row]) -> str:
    total = sum(r.tokens for r in rows) or 1
    return table(
        ["category", "tokens", "share", "usd", "method"],
        [[r.category, f"{r.tokens:,}", f"{r.tokens * 100 / total:.1f}%", usd(r.usd), r.method] for r in rows],
    )


def merge(all_rows: list[list[Row]]) -> list[Row]:
    out: dict[str, Row] = {}
    for rows in all_rows:
        for r in rows:
            m = out.setdefault(r.category, Row(r.category, 0, 0.0, 0, 0, 0, r.method))
            m.tokens += r.tokens
            m.usd += r.usd
            m.fresh += r.fresh
            m.cache_read += r.cache_read
            m.cache_write += r.cache_write
    return sorted(out.values(), key=lambda r: (-r.tokens, r.category))


def bar(frac: float, width: int = 30) -> str:
    n = round(max(0.0, min(1.0, frac)) * width)
    return "█" * n + "░" * (width - n)


CSS = "body{font:14px system-ui,sans-serif;margin:2rem;color:#1c1c1c}table{border-collapse:collapse;margin:1rem 0}td,th{padding:.25rem .75rem;border-bottom:1px solid #ddd;text-align:right}td:first-child,th:first-child{text-align:left}h2{margin-top:2rem}.b{background:#4a7;height:.7rem}"  # noqa: E501


def html_report(meta: dict[str, Any], per_request: list[dict[str, Any]], total: list[Row]) -> str:
    e = html.escape

    def tr(cells: list[str]) -> str:
        return "<tr>" + "".join(f"<td>{e(c)}</td>" for c in cells) + "</tr>"

    def tbl(rows: list[Row]) -> str:
        t = sum(r.tokens for r in rows) or 1
        body = "".join(
            tr([r.category, f"{r.tokens:,}", f"{r.tokens * 100 / t:.1f}%", usd(r.usd), r.method]) for r in rows
        )
        return (
            f"<table><tr><th>category</th><th>tokens</th><th>share</th><th>usd</th><th>method</th></tr>{body}</table>"
        )

    reqs = "".join(
        tr(
            [
                str(r["n"]),
                r["at"],
                r["model"],
                f"{r['input_total']:,}",
                f"{r['usage']['output']:,}",
                usd(r["usd"]),
            ]
        )
        for r in per_request
    )
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<title>agent-request-xray</title><style>{CSS}</style></head><body>"
        f"<h1>agent-request-xray</h1><p>{e(str(meta.get('agent', '')))} run, {len(per_request)} requests. "
        "Parts are a calibrated split of the provider's own usage (approx unless marked exact).</p>"
        f"<h2>Where the tokens went</h2>{tbl(total)}"
        "<h2>Requests</h2><table><tr><th>#</th><th>at</th><th>model</th><th>input</th><th>output</th><th>usd</th></tr>"
        f"{reqs}</table></body></html>"
    )
