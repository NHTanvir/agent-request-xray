"""Run directory: unique blocks by sha256, per-request references, mode 600 on POSIX."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def state_dir() -> Path:
    env = os.environ.get("AXR_STATE")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "agent-request-xray"
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "agent-request-xray"


def _private(path: Path) -> None:
    if sys.platform != "win32":
        os.chmod(path, 0o600)


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


class Run:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.count = 0

    @classmethod
    def create(cls, agent: str, root: Path | None = None) -> Run:
        root = (root or state_dir()) / "runs"
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        path = root / f"{stamp}-{agent}"
        n = 1
        while path.exists():
            n += 1
            path = root / f"{stamp}-{agent}-{n}"
        (path / "blocks").mkdir(parents=True)
        run = cls(path)
        run.write_meta({"agent": agent, "started": datetime.now(UTC).isoformat()})
        return run

    def write_meta(self, meta: dict[str, Any]) -> None:
        file = self.path / "meta.json"
        old = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        file.write_text(json.dumps({**old, **meta}, indent=2), encoding="utf-8")
        _private(file)

    def put_block(self, content: Any) -> str:
        data = canonical(content)
        sha = hashlib.sha256(data).hexdigest()
        file = self.path / "blocks" / f"{sha}.json"
        if not file.exists():
            file.write_bytes(data)
            _private(file)
        return sha

    def get_block(self, sha: str) -> Any:
        return json.loads((self.path / "blocks" / f"{sha}.json").read_text(encoding="utf-8"))

    def append(self, record: dict[str, Any]) -> None:
        file = self.path / "requests.jsonl"
        with self.lock:
            self.count += 1
            record = {"n": self.count, **record}
            new = not file.exists()
            with file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            if new:
                _private(file)

    def requests(self) -> list[dict[str, Any]]:
        file = self.path / "requests.jsonl"
        if not file.exists():
            return []
        out = []
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def meta(self) -> dict[str, Any]:
        file = self.path / "meta.json"
        return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def list_runs(root: Path | None = None) -> list[Path]:
    base = (root or state_dir()) / "runs"
    return sorted(p for p in base.iterdir() if p.is_dir()) if base.exists() else []


def find_run(ref: str | None, root: Path | None = None) -> Run:
    runs = list_runs(root)
    if not runs:
        raise LookupError("no captured runs yet. Run: axr run -- claude")
    if ref is None or ref == "latest":
        return Run(runs[-1])
    if re.fullmatch(r"-?\d+", ref) and int(ref) < 0:
        return Run(runs[int(ref)])
    hits = [p for p in runs if ref in p.name]
    if not hits:
        raise LookupError(f"no run matches '{ref}'")
    return Run(hits[-1])
