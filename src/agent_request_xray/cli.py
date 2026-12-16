"""axr: run | ls | show | window | waste | report | rm"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__
from .attribute import Row, attribute, exact_groups, rebuild_body
from .launch import run_agent
from .prices import Rates, load_snapshot, lookup
from .render import bar, html_report, merge, rows_table, table, usd
from .store import Run, find_run, list_runs


def _rows(
    run: Run,
    rec: dict[str, Any],
    rates_cache: dict[str, Rates | None],
    groups: dict[str, float] | None = None,
) -> list[Row]:
    model = rec.get("model", "")
    if model not in rates_cache:
        rates_cache[model] = lookup(model, load_snapshot())
    return attribute(rec["refs"], rec["usage"], rates_cache[model], groups)


def _count_tokens(body: dict[str, Any]) -> int:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("--exact needs ANTHROPIC_API_KEY (Anthropic count_tokens)")
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    payload = {
        k: v for k, v in body.items() if k in ("model", "messages", "system", "tools", "tool_choice", "thinking")
    }
    req = urllib.request.Request(
        f"{base}/v1/messages/count_tokens",
        data=json.dumps(payload).encode(),
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        return int(json.load(resp)["input_tokens"])


def _summaries(run: Run, exact: bool, only: int | None = None) -> tuple[list[dict[str, Any]], list[list[Row]]]:
    cache: dict[str, Rates | None] = {}
    out: list[dict[str, Any]] = []
    all_rows: list[list[Row]] = []
    for rec in run.requests():
        if only is not None and rec["n"] != only:
            continue
        groups = None
        if exact and rec.get("provider") == "anthropic":
            groups = exact_groups(rebuild_body(rec, run.get_block), _count_tokens)
        rows = _rows(run, rec, cache, groups)
        all_rows.append(rows)
        u = rec["usage"]
        out.append(
            {
                "n": rec["n"],
                "at": rec["at"],
                "model": rec.get("model", ""),
                "usage": u,
                "input_total": u["input"] + u["cache_read"] + u["cache_write"],
                "usd": sum(r.usd for r in rows),
                "parts": [
                    {
                        "category": r.category,
                        "tokens": r.tokens,
                        "usd": round(r.usd, 6),
                        "method": r.method,
                    }
                    for r in rows
                ],
            }
        )
    return out, all_rows


def cmd_ls(args: argparse.Namespace) -> int:
    runs = list_runs()
    if not runs:
        print("no captured runs yet. Run: axr run -- claude")
        return 0
    rows = []
    for p in runs:
        meta = Run(p).meta()
        rows.append([p.name, str(meta.get("requests", "?")), str(meta.get("exit", "running?"))])
    print(table(["run", "requests", "exit"], rows))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    run = find_run(args.run)
    per, rows = _summaries(run, args.exact, args.request)
    if args.json:
        print(json.dumps({"run": run.path.name, "agent": run.meta().get("agent"), "requests": per}, indent=2))
        return 0
    if not per:
        print("no requests captured in this run")
        return 0
    print(
        table(
            ["#", "model", "input", "output", "usd"],
            [
                [
                    str(r["n"]),
                    r["model"],
                    f"{r['input_total']:,}",
                    f"{r['usage']['output']:,}",
                    usd(r["usd"]),
                ]
                for r in per
            ],
        )
    )
    print()
    print(rows_table(merge(rows)))
    print("\nparts are a calibrated split of the provider's usage (approx unless marked exact)")
    return 0


def cmd_window(args: argparse.Namespace) -> int:
    run = find_run(args.run)
    recs = run.requests()
    if not recs:
        print("no requests captured in this run")
        return 0
    for rec in recs:
        u = rec["usage"]
        total = u["input"] + u["cache_read"] + u["cache_write"]
        print(f"#{rec['n']:<3} {bar(total / args.size)} {total:>9,} / {args.size:,}  ({total * 100 / args.size:.0f}%)")
    last = recs[-1]
    print(f"\nlast request (#{last['n']}):")
    print(rows_table(_rows(run, last, {})))
    return 0


def cmd_waste(args: argparse.Namespace) -> int:
    run = find_run(args.run)
    recs = run.requests()
    called: set[str] = {n for r in recs for n in r.get("called", [])}
    cache: dict[str, Rates | None] = {}
    cost: dict[str, tuple[int, float]] = {}
    for rec in recs:
        for row in _rows(run, rec, cache):
            if row.category.startswith("mcp:"):
                server = row.category[4:]
                if any(n.startswith(f"mcp__{server}__") for n in called):
                    continue
                t, c = cost.get(server, (0, 0.0))
                cost[server] = (t + row.tokens, c + row.usd)
    if not cost:
        print("no unused MCP servers found in this run")
        return 0
    print(
        table(
            ["unused mcp server", "tokens sent", "usd"],
            [[s, f"{t:,}", usd(c)] for s, (t, c) in sorted(cost.items(), key=lambda kv: -kv[1][1])],
        )
    )
    print("\nthese tool schemas were sent on every request and never called in this run")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    run = find_run(args.run)
    per, rows = _summaries(run, args.exact)
    out = Path(args.out or run.path / "report.html")
    out.write_text(html_report(run.meta(), per, merge(rows)), encoding="utf-8")
    print(out)
    return 0


def cmd_rm(args: argparse.Namespace) -> int:
    run = find_run(args.run)
    shutil.rmtree(run.path)
    print(f"removed {run.path.name}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    argv = [a for a in args.command if a != "--"] if args.command[:1] == ["--"] else args.command
    if not argv:
        print("usage: axr run [--agent claude|codex] -- <command...>", file=sys.stderr)
        return 2
    agent = args.agent or ("codex" if Path(argv[0]).stem.lower() == "codex" else "claude")
    return run_agent(agent, argv)


def build() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="axr",
        description="See what an AI coding agent sends to the API and what each part costs.",
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run an agent through a one-run capture proxy")
    r.add_argument("--agent", choices=["claude", "codex"])
    r.add_argument("command", nargs=argparse.REMAINDER)
    r.set_defaults(fn=cmd_run)
    sub.add_parser("ls", help="list captured runs").set_defaults(fn=cmd_ls)
    for name, fn, help_ in (
        ("show", cmd_show, "tokens and dollars per part"),
        ("window", cmd_window, "context growth per request"),
        ("waste", cmd_waste, "unused MCP schemas and their cost"),
        ("report", cmd_report, "static HTML report"),
        ("rm", cmd_rm, "delete a run"),
    ):
        s = sub.add_parser(name, help=help_)
        s.add_argument(
            "run",
            nargs="?",
            help="run name, part of it, or -1 for the previous one (default: latest)",
        )
        if name in ("show", "report"):
            s.add_argument(
                "--exact",
                action="store_true",
                help="size groups with Anthropic count_tokens differencing",
            )
        if name == "show":
            s.add_argument("--json", action="store_true")
            s.add_argument("--request", type=int, help="only this request number")
        if name == "window":
            s.add_argument("--size", type=int, default=200_000, help="context window size (default 200000)")
        if name == "report":
            s.add_argument("--out")
        s.set_defaults(fn=fn)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build().parse_args(argv)
    try:
        return int(args.fn(args))
    except (LookupError, RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
