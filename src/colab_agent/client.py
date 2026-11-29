"""A tiny OpenAI-compatible chat client with **no third-party dependencies**.

The point is not to replace the official SDK — it is to keep ``colab-agent ask``
working on a fresh Python install, and to keep the streaming path honest (the
proxy does not rewrite SSE, so this is also a live test of it).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Iterable
from typing import Callable


class ChatError(RuntimeError):
    """The remote endpoint answered with an error."""


def chat(
    base_url: str,
    token: str,
    model: str,
    messages: list[dict],
    temperature: float = 0.2,
    stream: bool = True,
    timeout: float = 900.0,
    on_delta: Callable[[str], None] | None = None,
) -> str:
    """Send a chat completion. Returns the assistant text.

    ``on_delta`` is called for every streamed fragment; if omitted, fragments
    are collected and returned in one piece.
    """
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": stream,
    }
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "authorization": f"Bearer {token or 'ollama'}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if not stream:
                body = json.loads(response.read().decode("utf-8"))
                return _first_message(body)
            return _read_sse(response, on_delta)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise ChatError(f"HTTP {exc.code} from {base_url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ChatError(f"cannot reach {base_url}: {getattr(exc, 'reason', exc)}") from exc
    except OSError as exc:
        # A tunnel that drops mid-request surfaces as ConnectionReset/Aborted,
        # not URLError. A traceback here would be useless to the user.
        raise ChatError(f"connection to {base_url} broke: {exc}") from exc


def _first_message(body: dict) -> str:
    try:
        return str(body["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError):
        raise ChatError(f"unexpected response shape: {json.dumps(body)[:300]}") from None


def _read_sse(response: Iterable[bytes], on_delta: Callable[[str], None] | None) -> str:
    pieces: list[str] = []
    for raw in response:
        line = raw.decode("utf-8", "replace").strip()
        if not line or not line.startswith("data:"):
            continue
        data = line[len("data:") :].strip()
        if data == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except json.JSONDecodeError:
            continue
        choices = chunk.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        text = delta.get("content")
        if not text:
            continue
        pieces.append(text)
        if on_delta is not None:
            on_delta(text)
    return "".join(pieces)


def read_prompt_file(path: str, limit: int = 24000) -> str:
    """Read a file for ``--file``, truncating with a visible marker."""
    import pathlib

    file_path = pathlib.Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"no such file: {path}")
    code = file_path.read_text(encoding="utf-8", errors="replace")
    if len(code) > limit:
        code = code[:limit] + f"\n\n# … truncated at {limit} chars (file has {len(code)})"
    return code
