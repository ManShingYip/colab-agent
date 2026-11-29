"""Model discovery — no model name is compiled in.

Two endpoints speak different dialects:

* Ollama exposes ``GET /api/tags`` with sizes and quantization details.
* Anything OpenAI-compatible exposes ``GET /v1/models`` with names only.

We try the rich one first and fall back, so this module works against Ollama,
llama.cpp's server, LM Studio, vLLM, or a remote gateway.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from .store import root_url


@dataclass
class ModelInfo:
    name: str
    size_bytes: int = 0
    parameter_size: str = ""
    quantization: str = ""

    @property
    def size_gb(self) -> float:
        return round(self.size_bytes / 1e9, 1) if self.size_bytes else 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "size_gb": self.size_gb,
            "parameter_size": self.parameter_size,
            "quantization": self.quantization,
        }


class ModelLookupError(RuntimeError):
    """The endpoint could not be asked which models it has."""


def _get_json(url: str, token: str, timeout: float) -> dict[str, object]:
    request = urllib.request.Request(url, headers={"authorization": f"Bearer {token or 'ollama'}"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def list_models(base_url: str, token: str = "", timeout: float = 20.0) -> list[ModelInfo]:
    """Return every model the remote host can serve right now."""
    root = root_url(base_url)

    try:
        payload = _get_json(f"{root}/api/tags", token, timeout)
        items = payload.get("models") or []
        models = [
            ModelInfo(
                name=str(item.get("name") or item.get("model") or ""),
                size_bytes=int(item.get("size") or 0),
                parameter_size=str((item.get("details") or {}).get("parameter_size") or ""),
                quantization=str((item.get("details") or {}).get("quantization_level") or ""),
            )
            for item in items
            if isinstance(item, dict)
        ]
        if models:
            return models
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        pass

    try:
        payload = _get_json(f"{base_url.rstrip('/')}/models", token, timeout)
    except urllib.error.HTTPError as exc:
        raise ModelLookupError(f"HTTP {exc.code} while listing models") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ModelLookupError(f"cannot reach {base_url}: {exc}") from exc

    items = payload.get("data") or payload.get("models") or []
    return [
        ModelInfo(name=str(item.get("id") or item.get("name") or ""))
        for item in items
        if isinstance(item, dict)
    ]


def resolve_model(requested: str, available: list[str]) -> str | None:
    """Match a name the user typed against what the host actually has.

    A bare family name (``devstral``) may resolve to its only tagged sibling
    (``devstral:24b``). A name that already carries a tag must match exactly —
    silently turning ``gpt-oss:120b`` into ``gpt-oss:20b`` would be worse than
    failing.
    """
    wanted = (requested or "").strip()
    if not wanted:
        return None
    if wanted in available:
        return wanted
    if ":" in wanted or "/" in wanted:
        return None
    matches = [name for name in available if name.split(":")[0] == wanted]
    return matches[0] if len(matches) == 1 else None


def pick_default(available: list[str]) -> str:
    """First available model, preferring a tagged one for predictability."""
    tagged = [name for name in available if ":" in name]
    return (tagged or available or [""])[0]
