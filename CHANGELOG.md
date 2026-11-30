# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versioning: SemVer.

## [Unreleased]

### Added

- `presets` now prints a `PULLABLE (single file)` column: one `hf.co/...` tag per GPU,
  verified on 2026-12-01 to name a single GGUF file, so `ollama pull` can fetch it.
  `caveats` in `presets.json` records the traps that make a tag look pullable when it
  is not: sharded quants, a tag that never existed, and sizes that belong to another quant.

## [0.1.0] — 2026-11-29

First release. Extracted from a personal `~/.colab-agent` toolkit and rebuilt so that
nothing about it is specific to one machine.

### Added

- `colab_agent.proxy` — token-protected, OpenAI-compatible passthrough. Refuses to start
  without `AGENT_TOKEN`; constant-time comparison; JSONL access log; unbuffered SSE relay;
  generic `/v1/{path}` forwarding so completions, embeddings, and future endpoints work
  without new code.
- Endpoint registry with **arbitrary names and counts** (no fixed `acc1/acc2/acc3`).
- Secrets split into `secrets.json` (mode `0600`) so `endpoints.json` can be shared.
- Platform-correct state directory: `%APPDATA%`, `~/Library/Application Support`, or
  `${XDG_CONFIG_HOME:-~/.config}`; overridable with `--home` / `COLAB_AGENT_HOME`.
  No implicit fallback to a legacy directory.
- `probe` with named failure states: `UNREACHABLE`, `TOKEN_BAD`, `NOT_FOUND`,
  `MODEL_MISSING`, `HTTP_ERROR`.
- Model discovery that prefers Ollama's `/api/tags` and falls back to `/v1/models`;
  `""` means auto.
- `sync` renderers: `opencode`, `cline`, `continue`, `litellm`, `env`, `curl`, `json`.
- `ask` — streaming chat client using only the standard library (no `openai` dependency).
- `presets.json` as data with a `checked_at` date; the CLI warns when it goes stale.
- `tools/build_notebook.py` generates the Colab notebook from `proxy.py` and
  `presets.json`; CI fails if the committed notebook is out of date.
- 73 offline tests, ruff lint/format, CI on Linux/macOS/Windows × Python 3.10–3.13.

### Design notes

- v1 registries with an inline `token` are read and silently migrated on the next save.
- `normalize_url` appends `/v1` **only** when the URL has no path, so gateways mounted at
  `/openai` are left alone.
- `resolve_model` refuses to downgrade an explicit tag: `gpt-oss:120b` will never resolve
  to `gpt-oss:20b`.
