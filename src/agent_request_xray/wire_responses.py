"""OpenAI Responses API (Codex): split a request into parts, read usage and calls from the answer."""

from __future__ import annotations

import json
from typing import Any

from .wire_anthropic import Part, _events


def split_request(body: dict[str, Any]) -> list[Part]:
    parts: list[Part] = []
    plain: list[Any] = []
    servers: dict[str, list[Any]] = {}
    for tool in body.get("tools") or []:
        name = str(tool.get("name", ""))
        server = tool.get("server_label") if tool.get("type") == "mcp" else None
        if not server and name.startswith("mcp__") and name.count("__") >= 2:
            server = name.split("__")[1]
        if server:
            servers.setdefault(str(server), []).append(tool)
        else:
            plain.append(tool)
    if body.get("instructions"):
        parts.append(Part("system", "system", body["instructions"]))
    if plain:
        parts.append(Part("tool_schemas", "tools", plain))
    for server, tools in servers.items():
        parts.append(Part(f"mcp:{server}", "tools", tools))
    items = body.get("input")
    if isinstance(items, str):
        items = [{"type": "message", "role": "user", "content": items}]
    names: dict[str, str] = {}
    for i, item in enumerate(items or []):
        kind = item.get("type", "message")
        role = item.get("role", "user")
        if kind == "function_call":
            names[str(item.get("call_id"))] = str(item.get("name"))
            cat = "assistant_text"
        elif kind == "function_call_output":
            cat = f"tool_result:{names.get(str(item.get('call_id')), 'unknown')}"
        elif kind == "reasoning":
            cat = "thinking"
        elif kind == "message":
            has_image = isinstance(item.get("content"), list) and any(
                isinstance(c, dict) and c.get("type") == "input_image" for c in item["content"]
            )
            cat = "images" if has_image else ("assistant_text" if role == "assistant" else "user_text")
        else:
            cat = "assistant_text"
        parts.append(Part(cat, "messages", {"msg": i, "role": role, "content": item}))
    return parts


def read_response(text: str) -> tuple[dict[str, int], list[str], str]:
    usage = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0}
    called: list[str] = []
    model = ""

    def take(response: dict[str, Any]) -> None:
        nonlocal model
        u = response.get("usage") or {}
        cached = int((u.get("input_tokens_details") or {}).get("cached_tokens") or 0)
        usage["input"] = max(usage["input"], int(u.get("input_tokens") or 0) - cached)
        usage["cache_read"] = max(usage["cache_read"], cached)
        usage["output"] = max(usage["output"], int(u.get("output_tokens") or 0))
        model = str(response.get("model") or model)
        for item in response.get("output") or []:
            if item.get("type") == "function_call":
                called.append(str(item.get("name")))

    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            take(json.loads(stripped))
        except json.JSONDecodeError:
            pass
        return usage, called, model
    for ev in _events(text):
        if ev.get("type") in ("response.completed", "response.incomplete"):
            take(ev.get("response") or {})
    return usage, called, model
