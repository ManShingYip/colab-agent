# colab-agent

<p>
  <a href="https://colab.research.google.com/github/ManShingYip/colab-agent/blob/main/notebook/colab_ollama_server.ipynb"><img alt="Open in Colab" src="https://colab.research.google.com/assets/colab-badge.svg"></a>
  <a href="https://github.com/ManShingYip/colab-agent/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/ManShingYip/colab-agent/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%20%7C%203.13-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="No Docker" src="https://img.shields.io/badge/docker-none-brightgreen">
</p>

**Turn a Google Colab GPU into a token-protected, OpenAI-compatible endpoint — and keep it working when the URL changes tomorrow.**

```
pipx install git+https://github.com/ManShingYip/colab-agent
```

> Not on PyPI yet — installing from git is the same code. Swap in `pipx install colab-agent`
> once the first release lands.

No Docker. No database. No hard-coded home directory, account count, port, or model name.

---

## The problem this solves

Renting a GPU by opening a notebook is easy. Living with it is not:

| What happens | What it costs you |
|---|---|
| The tunnel gives you a **new URL every restart** | You edit your editor's config, every single day |
| `cloudflared --url …` publishes **Ollama with no auth** | Anyone who scans the URL gets your GPU for free |
| The runtime dies overnight | Your editor shows a timeout, not "the tunnel closed" |
| You have two Google accounts | Two configs, two sets of notes, one mistake away from sending a request to the wrong place |
| You want to try a different model | Re-run the notebook, or edit JSON by hand |

`colab-agent` fixes the *lifecycle*, not the model. It is three small pieces:

1. **A proxy that runs inside Colab** (`agent_proxy.py`) — bearer-token auth, one JSON log line per request, transparent `POST /v1/*` passthrough including SSE. Ollama itself stays bound to loopback.
2. **A local registry** — named endpoints (`lab`, `spare`, `borrowed`, …call them anything), stored in a platform-correct config directory, with tokens kept in a separate `0600` file.
3. **A probe that names the failure** — `UNREACHABLE` / `TOKEN_BAD` / `NOT_FOUND` / `MODEL_MISSING` instead of a stack trace.

<p align="center">
  <img src="docs/diagram.svg" alt="editor → tunnel → proxy → Ollama" width="720">
</p>

```
your editor ──HTTPS + Bearer──► https://xxx.trycloudflare.com
                                     │  cloudflared / tailscale / ssh -L
                                     ▼
                             127.0.0.1:8000   agent_proxy.py   ← auth · logging · passthrough
                                     ▼
                             127.0.0.1:11434  Ollama / llama.cpp / vLLM
                                     └── Colab VM (GPU)
```

---

## Honest comparison

There are good projects in this space. Here is where they stop and this one starts —
star counts read from the GitHub API on 2026-11-29, not from memory:

| Project | ★ | Colab | Public tunnel | Token auth | Endpoint registry | Multi-host failover |
|---|---:|---|:---:|:---:|:---:|:---:|
| `enescingoz/colab-llm` | 153 | ✅ | cloudflared | ❌ | ❌ | ❌ |
| `Luxadevi/Ollama-Colab-Integration` | 131 | ✅ | — | ❌ | ❌ | ❌ |
| `Netz00/colabollama` | 1 | ✅ | ssh `-L` | SSH only | ❌ | ❌ |
| `nazdridoy/nazOllama_colab_API` | 5 | ✅ | cloudflared | ❌ | ❌ | ❌ |
| `Mirrowel/LLM-API-Key-Proxy` | 565 | ❌ | — | ✅ | ✅ | ✅ |
| `BerriAI/litellm` | 64k | ❌ | — | ✅ | ✅ | ✅ |
| **colab-agent** | — | ✅ | any | ✅ | ✅ | ⚠️ probe + `use` |

Two things are genuinely missing from the alternatives:

* **Ephemeral-endpoint lifecycle.** LiteLLM and new-api assume upstream URLs are stable.
  A Colab URL that expires every morning is a different problem — it needs a *name*
  that stays put and a value that keeps changing.
* **Zero-install safety.** The single-file notebook crowd gets a URL in sixty seconds
  and a public, unauthenticated model server along with it. Here the proxy refuses to
  boot without a token.

If you already run LiteLLM and just want one more upstream, use `colab-agent sync --format litellm`
and let LiteLLM do the failover. This project deliberately does not compete there.

---

## Quick start

### 1. On Colab (2 minutes)

Open [`notebook/colab_ollama_server.ipynb`](notebook/colab_ollama_server.ipynb) in Colab,
pick **Runtime → Change runtime type → L4**, then **Run all**.

The last cell prints:

```
colab-agent add colab --url https://something.trycloudflare.com --token 3f9… --model devstral:24b
```

### 2. On your machine (1 minute)

```bash
pipx install git+https://github.com/ManShingYip/colab-agent
```

Paste the command Colab printed. That is the whole setup.

```bash
colab-agent probe --update
```

```
state: C:\Users\you\AppData\Roaming\colab-agent

 *  ID     STATE  DETAIL
    colab  OK     qwen3.8:27b, devstral:24b

usable: 1/1   (* = active)
```

### 3. Tomorrow

The runtime is gone and the URL changed. Open the notebook, **Run all**, paste the new
one-liner. Your editor config never changes, because it points at the *name* `colab`,
not at a URL.

---

## CLI

```
colab-agent [--home DIR] <command>
```

| Command | What it does |
|---|---|
| `list` | Every endpoint, its URL, model, and last successful probe |
| `add ID --url … --token …` | Register a new endpoint (any name, any number) |
| `set ID …` | Change URL / token / model / context; `--clear-token` erases it |
| `use ID` | Make it the default |
| `rm ID` | Forget it (and its token) |
| `probe [ID…] --update` | Check liveness; `--update` records results |
| `models [ID]` | Ask the host which models it actually has (`--json` for scripts) |
| `set-model ID devstral` | Switch model without restarting Colab |
| `sync --format …` | Render config for your client (see below) |
| `presets` | GPU → model suggestions and one verified single-file `hf.co` tag, read from data with a `checked_at` date |
| `doctor` | Resolved paths, file permissions, token presence |
| `ask "…" [--file x.py]` | One-shot prompt, streamed, using only the stdlib |

Exit codes: `0` success, `1` failure, `2` usage error. Every command is scriptable.

---

## Connecting a client

```bash
colab-agent sync --format cline      # values to paste into Cline / Roo Code / Kilo
colab-agent sync --format opencode   # provider block + secrets/colab.key
colab-agent sync --format continue   # ~/.continue/config.yaml block
colab-agent sync --format litellm    # config.yaml fragment
colab-agent sync --format env        # bash + PowerShell exports
colab-agent sync --format curl       # a smoke test that needs no Python
colab-agent sync --format json       # for your own script
```

Anything that speaks OpenAI works:

```python
from openai import OpenAI

client = OpenAI(base_url="https://xxx.trycloudflare.com/v1", api_key="<token>")
print(client.chat.completions.create(
    model="devstral:24b",
    messages=[{"role": "user", "content": "hi"}],
).choices[0].message.content)
```

---

## Where state lives

Resolution order — no path is compiled in:

1. `--home DIR`
2. `$COLAB_AGENT_HOME`
3. Platform default

| OS | Directory |
|---|---|
| Windows | `%APPDATA%\colab-agent` |
| macOS | `~/Library/Application Support/colab-agent` |
| Linux | `${XDG_CONFIG_HOME:-~/.config}/colab-agent` |

Two files:

```
endpoints.json   names, URLs, model choices, last probe results   (safe to share)
secrets.json     bearer tokens, mode 0600 on POSIX                (never share)
```

There is intentionally **no** implicit fallback to `~/.colab-agent`. A fresh install
should not adopt somebody else's registry. Set `COLAB_AGENT_HOME` if you want one.

The file looks like this — the format is versioned and unknown keys are ignored:

```json
{
  "version": 2,
  "active": "colab",
  "endpoints": {
    "colab": {
      "base_url": "https://xxx.trycloudflare.com/v1",
      "model": "devstral:24b",
      "gpu": "L4",
      "context": 16384,
      "last_ok": "2026-11-29T04:12:07+00:00",
      "last_error": ""
    }
  }
}
```

A `model` of `""` means *auto*: use whatever the host reports first.

---

## Security model

**Threat:** a `trycloudflare.com` URL is public and unauthenticated by default. Bots scan
the certificate-transparency logs continuously; an open Ollama endpoint is found in minutes.

**Mitigations, in order of importance:**

1. The proxy **refuses to start** without `AGENT_TOKEN` (override: `--insecure`, loopback only).
2. Tokens are compared with `hmac.compare_digest`; failures return a bare `401`.
3. Each request is one JSON line in `/tmp/colab-agent-access.log` — `grep '"auth_fail"'`
   shows scans, and rotating the token is one notebook re-run.
4. Tokens live in `secrets.json` (0600), never in `endpoints.json`, never in the notebook output
   you commit.
5. The model server binds to `127.0.0.1`; only the proxy is exposed.

**Not mitigated — read this:**

* Traffic crosses Google and Cloudflare. Assume it is logged. Do not send passwords,
  personal data, or anything confidential.
* A leaked token is a leaked GPU. Rotate by re-running the first notebook cell.
* Colab's terms still apply. This project is for *your own* interactive use of *your own*
  runtime; it is not a way to resell Colab capacity.

---

## Troubleshooting

`colab-agent probe` is the first thing to run — it separates the four failures.

| State | Meaning | Fix |
|---|---|---|
| `UNREACHABLE` | Runtime dead, tunnel closed, or port not forwarded | Re-run the notebook's last two cells |
| `TOKEN_BAD` | Tunnel is up, token is stale | Re-run the first cell, paste the new token |
| `NOT_FOUND` | Wrong port, or the URL lost `/v1` | Check the tunnel target is `127.0.0.1:8000` |
| `MODEL_MISSING` | Host is fine, model not pulled | `!ollama pull …` then `colab-agent set-model` |
| `HTTP 502/503` | Proxy is up, Ollama is not | Look at `/tmp/ollama.log` in Colab |
| First request hangs | A large model loading into VRAM | Normal; `PROXY_TIMEOUT` defaults to 900 s |

Full notebook-side table: the last cell of [`notebook/colab_ollama_server.ipynb`](notebook/colab_ollama_server.ipynb).

---

## FAQ

**Why not just use `cloudflared --url http://127.0.0.1:11434`?**
Because that publishes an unauthenticated model server to the internet for as long as the
tunnel lives. That is the entire reason `agent_proxy.py` exists.

**Why not LiteLLM?**
If you want one gateway in front of five providers, use LiteLLM — it is excellent. If you
want "my Colab URL changed again and I have ninety seconds", you want a registry and a
probe, not a proxy server with a config file.

**Can I use it without Colab?**
Yes. Anything with a GPU and an OpenAI-compatible server works: a desktop, a rented box,
a Mac. The notebook is a convenience, not a requirement.

**Does it support streaming?**
Yes. `POST /v1/chat/completions` with `"stream": true` is relayed byte-for-byte, unbuffered.

**Why is there no default model?**
Model tags are renamed and re-quantised constantly. A default compiled into the source is
wrong within a release cycle, so `presets.json` carries a `checked_at` date and the CLI warns
when it goes stale; `colab-agent models` asks the host instead of guessing. The same table
lists one verified single-file `hf.co` tag per GPU, because a quant split across shards
cannot be pulled by tag at all.

**Does `sync` ever overwrite my editor's config?**
No. It writes `secrets/colab.key` and prints the block. Merging is your call — except for
`--output`, which writes only the file you name.

---

## Development

```bash
git clone https://github.com/ManShingYip/colab-agent
cd colab-agent
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev,proxy]"

pytest
ruff check . && ruff format --check .
python tools/build_notebook.py --check
```

The notebook is **generated** from `src/colab_agent/proxy.py` and `presets.json`; a test fails
if the committed `.ipynb` is stale, so the proxy can never drift into two copies.

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

---

## License

MIT. See [LICENSE](LICENSE).

Not affiliated with Google, Cloudflare, or Ollama.
