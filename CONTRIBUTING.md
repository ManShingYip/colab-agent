# Contributing

Thanks for looking. This is a small project with a narrow scope — the fastest way to get a
change merged is to keep it inside that scope.

## What belongs here

* Making an **ephemeral** GPU endpoint usable from a normal editor.
* Making the default path **safe** (auth on, secrets separated, no silent fallbacks).
* Making failures **nameable** (`probe` says which of the four things broke).
* Anything that removes a hard-coded assumption: a path, an account count, a port, a model
  tag, an editor.

## What does not

* A general-purpose LLM gateway. Use [LiteLLM](https://github.com/BerriAI/litellm); we
  interoperate via `colab-agent sync --format litellm`.
* Anything that ships a model name as a compiled-in default. Model tags rot in weeks —
  put it in `presets.json` with a `checked_at` date, or discover it from the host.
* Weakening authentication defaults.

## Getting set up

```bash
git clone https://github.com/ManShingYip/colab-agent
cd colab-agent
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev,proxy]"
```

## Before you open a PR

```bash
pytest
ruff check .
ruff format --check .
python tools/build_notebook.py --check
```

All four must pass; CI runs them on Linux, macOS, and Windows across Python 3.10-3.13.

## Editing the notebook

**Do not edit `notebook/colab_ollama_server.ipynb` by hand.** It is generated:

```bash
python tools/build_notebook.py
```

Sources of truth:

| What you want to change | Edit |
|---|---|
| The proxy, auth, logging | `src/colab_agent/proxy.py` |
| GPU → model suggestions | `src/colab_agent/presets.json` |
| Notebook prose, cells, tunnelling | `tools/build_notebook.py` |

A test rebuilds the notebook and compares it byte-for-byte, so a stale `.ipynb` cannot land.

## Tests

* No network access. `tests/stubs.py` runs a local HTTP server that imitates the proxy.
* Every test that touches state uses `tmp_path`; nothing reads your real config directory.
* New behaviour needs a test that would fail without it.

## Style

* Python 3.10+ (3.9 reached end-of-life in October 2025). Keep
  `from __future__ import annotations` at the top of every module so annotations stay lazily
  evaluated rather than becoming runtime work.
* `ruff` decides formatting; do not argue with it in review.
* User-facing CLI text is English (so it can be pasted into issues); documentation is
  English with a Traditional Chinese translation in `README.zh-HK.md`.
* Prefer a clear error over a clever fallback. Silent recovery is how people send requests
  to the wrong GPU.

## Commits and PRs

Conventional-ish prefixes are welcome (`feat:`, `fix:`, `docs:`). One logical change per PR.
If your change alters the registry schema, bump `SCHEMA_VERSION` and say so in the PR.

## Security issues

Please do not open a public issue — see [SECURITY.md](SECURITY.md).
