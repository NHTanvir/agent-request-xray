# agent-request-xray: see what Claude Code and Codex send to the API, and what each part costs

```
uvx agent-request-xray run -- claude     # or:  axr run -- codex
axr show            # tokens and dollars per part: system, tool_schemas, mcp:<server>, user_text, tool_result:<tool> ...
axr window          # context growth, request by request
axr waste           # MCP servers whose schemas were sent every time and never called, with cost
axr report          # one static HTML file (strict CSP, no server)
```

- **One run, then it stops.** A reverse proxy starts on an ephemeral 127.0.0.1 port for the one process you launch and stops when it exits. No boot service, no shell wrappers.
- **No certificate authority.** Claude Code goes through `ANTHROPIC_BASE_URL`; Codex through a per-run custom provider (`-c model_providers.axr...`, API-key auth). ChatGPT-login Codex traffic is not captured.
- **Stdlib only.** No mitmproxy tree. Windows is supported (UTF-8 everywhere; ruff `PLW1514` forbids `open()` without an encoding).
- **Honest sizes.** The provider's own `usage` is the truth. The split into parts is a byte-proportional share of it, labelled `approx`, and the rows always sum to the real input tokens. `--exact` (Anthropic, needs `ANTHROPIC_API_KEY`) measures tools, system and messages with `count_tokens` differencing (`exact-group`); inside each group the split stays proportional.
- **Cache assumption.** The prompt cache covers the start of the prompt: the first `cache_read` tokens are priced as reads, the next `cache_creation` tokens as writes.
- **Secrets stripped.** `Authorization`, `x-api-key` and cookies are never written; capture files are mode 600 (POSIX). Prompts and tool results are stored as sent, so treat a run folder like a transcript.
- **Never breaks the agent.** If storing fails, traffic still passes; the agent's exit code is `axr run`'s exit code. The proxy asks upstream for uncompressed responses (`Accept-Encoding: identity`) so it can read them.

Runs live in `~/.local/state/agent-request-xray/runs/<ts>-<agent>/` (`AXR_STATE` to move it): `meta.json`, `requests.jsonl`, `blocks/<sha256>.json` (each distinct part stored once).

Prices come from a dated LiteLLM snapshot bundled in the package, never refreshed automatically. A model missing from it shows `$0.0000`.

## Limits

- Not run yet against a real Claude Code or Codex session in this repo's build environment; the Anthropic and Responses parsers follow the documented wire formats and the local fixtures.
- Only requests to `/v1/messages` and `/responses` are analysed.

MIT licensed.
