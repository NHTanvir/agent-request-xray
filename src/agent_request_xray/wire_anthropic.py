"""Anthropic Messages API: split a request into parts, read usage and tool calls from the answer."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class Part:
    category: str
    group: str
    content: Any


def _text_of(block: Any) -> str:
    return block if isinstance(block, str) else json.dumps(block, ensure_ascii=False)


def _server(tool_name: str) -> str | None:
    if tool_name.startswith("mcp__"):
        bits = tool_name.split("__")
        return bits[1] if len(bits) > 2 else None
    return None


def split_request(body: dict[str, Any]) -> list[Part]:
    """Parts in prompt order: tools, system, then each message block."""
    parts: list[Part] = []
    plain: list[Any] = []
    servers: dict[str, list[Any]] = {}
    for tool in body.get("tools") or []:
        server = _server(str(tool.get("name", "")))
        if server:
            servers.setdefault(server, []).append(tool)
        else:
            plain.append(tool)
    if plain:
        parts.append(Part("tool_schemas", "tools", plain))
    for server, tools in servers.items():
        parts.append(Part(f"mcp:{server}", "tools", tools))
    if body.get("system"):
        parts.append(Part("system", "system", body["system"]))
    names: dict[str, str] = {}
    for i, message in enumerate(body.get("messages") or []):
        role = message.get("role", "user")
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        for block in blocks:
            kind = block.get("type") if isinstance(block, dict) else "text"
            if kind == "tool_use":
                names[str(block.get("id"))] = str(block.get("name"))
            if kind == "tool_result":
                cat = f"tool_result:{names.get(str(block.get('tool_use_id')), 'unknown')}"
            elif kind in ("thinking", "redacted_thinking"):
                cat = "thinking"
            elif kind == "image":
                cat = "images"
            else:
                cat = "assistant_text" if role == "assistant" else "user_text"
            parts.append(Part(cat, "messages", {"msg": i, "role": role, "content": block}))
    return parts


def _events(text: str) -> list[dict[str, Any]]:
    out = []
    for line in text.splitlines():
        if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]"):
            try:
                out.append(json.loads(line[5:]))
            except json.JSONDecodeError:
                continue
    return out


def read_response(text: str) -> tuple[dict[str, int], list[str], str]:
    """(usage, called tool names, model) from a JSON body or an SSE stream."""
    usage = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0}
    called: list[str] = []
    model = ""

    def take(u: dict[str, Any]) -> None:
        usage["input"] = max(usage["input"], int(u.get("input_tokens") or 0))
        usage["cache_read"] = max(usage["cache_read"], int(u.get("cache_read_input_tokens") or 0))
        usage["cache_write"] = max(usage["cache_write"], int(u.get("cache_creation_input_tokens") or 0))
        usage["output"] = max(usage["output"], int(u.get("output_tokens") or 0))

    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            body = json.loads(stripped)
        except json.JSONDecodeError:
            body = {}
        take(body.get("usage") or {})
        model = str(body.get("model") or "")
        called = [str(b.get("name")) for b in body.get("content") or [] if b.get("type") == "tool_use"]
        return usage, called, model
    for ev in _events(text):
        if ev.get("type") == "message_start":
            msg = ev.get("message") or {}
            model = str(msg.get("model") or model)
            take(msg.get("usage") or {})
        elif ev.get("type") == "message_delta":
            take(ev.get("usage") or {})
        elif ev.get("type") == "content_block_start":
            block = ev.get("content_block") or {}
            if block.get("type") == "tool_use":
                called.append(str(block.get("name")))
    return usage, called, model
