"""Start the agent with one proxy for this run only; stop the proxy when the agent exits."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import capture
from .proxy import Exchange, make_server, serve_in_thread
from .store import Run

DEFAULTS = {"claude": "https://api.anthropic.com", "codex": "https://api.openai.com"}


def codex_overrides(port: int) -> list[str]:
    base = f"http://127.0.0.1:{port}/v1"
    return [
        "-c", f'model_providers.axr.base_url="{base}"',
        "-c", 'model_providers.axr.name="axr"',
        "-c", 'model_providers.axr.env_key="OPENAI_API_KEY"',
        "-c", 'model_providers.axr.wire_api="responses"',
        "-c", 'model_provider="axr"',
    ]  # fmt: skip


def run_agent(agent: str, argv: list[str], state: Path | None = None, upstream: str | None = None) -> int:
    if agent not in DEFAULTS:
        raise ValueError("agent must be claude or codex")
    exe = shutil.which(argv[0]) or argv[0]
    run = Run.create(agent, state)
    target = (
        upstream or os.environ.get("ANTHROPIC_BASE_URL" if agent == "claude" else "OPENAI_BASE_URL") or DEFAULTS[agent]
    )
    if agent == "codex" and target.rstrip("/").endswith("/v1"):
        target = target.rstrip("/")[:-3]

    def on_exchange(ex: Exchange) -> None:
        try:
            capture.record(run, ex)
        except Exception as error:
            print(
                f"agent-request-xray: capture failed ({error}); the agent is unaffected",
                file=sys.stderr,
            )

    server = make_server(target, on_exchange)
    port = server.server_address[1]
    serve_in_thread(server)
    env = dict(os.environ)
    cmd = [exe, *argv[1:]]
    if agent == "claude":
        env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{port}"
    else:
        if not env.get("OPENAI_API_KEY"):
            print(
                "agent-request-xray: Codex needs OPENAI_API_KEY (ChatGPT-login traffic is not captured)",
                file=sys.stderr,
            )
        cmd = [exe, *codex_overrides(port), *argv[1:]]
    print(f"agent-request-xray: capturing to {run.path} (proxy 127.0.0.1:{port})", file=sys.stderr)
    try:
        code = subprocess.call(cmd, env=env)
    except OSError as error:
        print(f"agent-request-xray: cannot start {argv[0]}: {error}", file=sys.stderr)
        code = 127
    finally:
        server.shutdown()
        server.server_close()
    run.write_meta({"exit": code, "requests": run.count})
    return code
