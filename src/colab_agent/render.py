"""Turn an endpoint into whatever your editor wants to eat.

Every renderer is a pure function of ``(endpoint, token, model)`` — no file
system, no network. The CLI decides what to write where. That split keeps the
formats testable and makes adding a new client a ten-line change.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from .store import Endpoint

FORMATS = ("opencode", "cline", "continue", "litellm", "env", "curl", "json")


def _model(endpoint: Endpoint, model: str = "") -> str:
    return model or endpoint.model or "<model-name>"


def _context(endpoint: Endpoint) -> int:
    return endpoint.context or 16384


def render_opencode(endpoint: Endpoint, token: str, model: str = "", api_key_expr: str = "") -> str:
    """Provider block for opencode (``~/.config/opencode/opencode.jsonc``)."""
    model_name = _model(endpoint, model)
    context = _context(endpoint)
    provider = {
        "provider": {
            "colab": {
                "npm": "@ai-sdk/openai-compatible",
                "name": f"Colab ({endpoint.id})",
                "options": {
                    "baseURL": endpoint.base_url,
                    "apiKey": api_key_expr or token,
                    "timeout": 900000,
                    "headerTimeout": 600000,
                    "chunkTimeout": 300000,
                },
                "models": {
                    model_name: {
                        "name": f"{model_name} (Colab {endpoint.id})",
                        "tool_call": True,
                        "temperature": True,
                        "limit": {"context": context, "output": max(context // 2, 1024)},
                    }
                },
            }
        }
    }
    return json.dumps(provider, indent=2, ensure_ascii=False)


def render_cline(endpoint: Endpoint, token: str, model: str = "") -> str:
    """Values to type into Cline / Roo Code / Kilo Code (they share this form)."""
    return "\n".join(
        [
            "Provider:      OpenAI Compatible",
            "Base URL:      " + endpoint.base_url,
            "API Key:       " + (token or "<token>"),
            "Model ID:      " + _model(endpoint, model),
            "Context:       " + str(_context(endpoint)),
            "",
            "Both Cline and Roo Code accept the base URL with or without /v1;",
            "use the URL exactly as printed above.",
        ]
    )


def render_continue(endpoint: Endpoint, token: str, model: str = "") -> str:
    """A block for ``~/.continue/config.yaml``."""
    return "\n".join(
        [
            "models:",
            f"  - name: colab-{endpoint.id}",
            "    provider: openai",
            f"    model: {_model(endpoint, model)}",
            f"    apiBase: {endpoint.base_url}",
            f"    apiKey: {token or '<token>'}",
            f"    contextLength: {_context(endpoint)}",
            "    roles: [chat, edit, apply]",
        ]
    )


def render_litellm(endpoint: Endpoint, token: str, model: str = "") -> str:
    """A fragment for a LiteLLM ``config.yaml`` — lets LiteLLM own the failover."""
    model_name = _model(endpoint, model)
    return "\n".join(
        [
            "model_list:",
            f"  - model_name: colab-{endpoint.id}",
            "    litellm_params:",
            f"      model: openai/{model_name}",
            f"      api_base: {endpoint.base_url}",
            f"      api_key: {token or '<token>'}",
            "      timeout: 900",
        ]
    )


def render_env(endpoint: Endpoint, token: str, model: str = "") -> str:
    """Environment variables understood by most OpenAI SDKs and CLI tools."""
    model_name = _model(endpoint, model)
    return "\n".join(
        [
            "# bash / zsh",
            f"export OPENAI_BASE_URL='{endpoint.base_url}'",
            f"export OPENAI_API_KEY='{token or '<token>'}'",
            f"export OPENAI_MODEL='{model_name}'",
            "",
            "# PowerShell",
            f"$env:OPENAI_BASE_URL = '{endpoint.base_url}'",
            f"$env:OPENAI_API_KEY = '{token or '<token>'}'",
            f"$env:OPENAI_MODEL = '{model_name}'",
        ]
    )


def render_curl(endpoint: Endpoint, token: str, model: str = "") -> str:
    """A copy-paste smoke test that does not need this package installed."""
    body = json.dumps(
        {
            "model": _model(endpoint, model),
            "messages": [{"role": "user", "content": "reply with one word: ready"}],
            "stream": False,
        }
    )
    return "\n".join(
        [
            f"curl -sS '{endpoint.base_url}/chat/completions' \\",
            f"  -H 'authorization: Bearer {token or '<token>'}' \\",
            "  -H 'content-type: application/json' \\",
            f"  -d '{body}'",
        ]
    )


def render_json(endpoint: Endpoint, token: str, model: str = "") -> str:
    """Everything a script needs, in one object."""
    return json.dumps(
        {
            "id": endpoint.id,
            "base_url": endpoint.base_url,
            "token": token,
            "model": _model(endpoint, model),
            "context": _context(endpoint),
            "gpu": endpoint.gpu,
        },
        indent=2,
        ensure_ascii=False,
    )


RENDERERS: dict[str, Callable[..., str]] = {
    "opencode": render_opencode,
    "cline": render_cline,
    "continue": render_continue,
    "litellm": render_litellm,
    "env": render_env,
    "curl": render_curl,
    "json": render_json,
}


def render(
    fmt: str, endpoint: Endpoint, token: str, model: str = "", api_key_expr: str = ""
) -> str:
    """Render one format. ``api_key_expr`` only affects ``opencode``."""
    try:
        function = RENDERERS[fmt]
    except KeyError:
        raise ValueError(f"unknown format {fmt!r}; choose from {', '.join(FORMATS)}") from None
    if fmt == "opencode":
        return render_opencode(endpoint, token, model, api_key_expr)
    return function(endpoint, token, model)
