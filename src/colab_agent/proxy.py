"""Token-protected OpenAI-compatible proxy.

Run this on the machine that owns the GPU — in Colab, that is the VM, not your
laptop::

    AGENT_TOKEN=<random> python -m colab_agent.proxy

It binds ``127.0.0.1:8000`` and forwards to a local model server (Ollama,
llama.cpp, vLLM, LM Studio…). Put a tunnel in front of it — Cloudflare,
Tailscale, or an SSH port-forward — and the public URL is useless to anyone
without the token.

Why a proxy at all
------------------
Ollama has no authentication. ``cloudflared --url http://127.0.0.1:11434``
publishes your GPU to the internet for as long as the tunnel lives. Every
public Colab notebook that skips this step is somebody else's free GPU.

Design notes
------------
* ``hmac.compare_digest`` — constant-time comparison; no byte-by-byte oracle.
* A wrong token always returns the same bare ``401``.
* Empty ``AGENT_TOKEN`` refuses to boot unless started with ``--insecure``.
* Every request is appended as one JSON line, so ``tail -f`` works and
  ``grep '"auth_fail"'`` shows scans.
* ``/v1/*`` is a transparent passthrough: chat, completions, embeddings,
  whatever the upstream implements — streaming bytes are not buffered.

Environment
-----------
``AGENT_TOKEN``        Bearer token. Required unless ``--insecure``.
``OLLAMA_UPSTREAM``    default ``http://127.0.0.1:11434``
``PROXY_TIMEOUT``      default ``600`` seconds (first load of a big model is slow)
``PROXY_LOG``          default ``<tmp>/colab-agent-access.log``
``PROXY_HOST``         default ``127.0.0.1``
``PROXY_PORT``         default ``8000``
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import sys
import tempfile
import time
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

UPSTREAM = os.environ.get("OLLAMA_UPSTREAM", "http://127.0.0.1:11434").rstrip("/")
TOKEN = os.environ.get("AGENT_TOKEN", "").strip()
TIMEOUT = float(os.environ.get("PROXY_TIMEOUT", "600"))
LOG_PATH = os.environ.get(
    "PROXY_LOG", os.path.join(tempfile.gettempdir(), "colab-agent-access.log")
)
HOST = os.environ.get("PROXY_HOST", "127.0.0.1")
PORT = int(os.environ.get("PROXY_PORT", "8000"))

_EXPECTED = f"Bearer {TOKEN}".encode()

app = FastAPI(
    title="Colab Agent Proxy",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


# --------------------------------------------------------------------------- #
# auth + logging
# --------------------------------------------------------------------------- #


def _log(entry: dict[str, Any]) -> None:
    """One JSON object per line; logging must never break a request."""
    try:
        entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _client_ip(request: Request) -> str:
    for header in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _require_token(request: Request) -> None:
    if not TOKEN:
        return
    supplied = request.headers.get("authorization", "").encode("utf-8")
    if not hmac.compare_digest(supplied, _EXPECTED):
        _log({"event": "auth_fail", "ip": _client_ip(request), "path": request.url.path})
        raise HTTPException(status_code=401, detail="invalid or missing token")


@app.middleware("http")
async def access_log(request: Request, call_next):
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        if request.url.path != "/health":
            _log(
                {
                    "event": "request",
                    "ip": _client_ip(request),
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "ms": round((time.perf_counter() - started) * 1000),
                }
            )


# --------------------------------------------------------------------------- #
# introspection
# --------------------------------------------------------------------------- #


@app.get("/health")
async def health(request: Request):
    """What the probe needs: is the tunnel up, is the token right, which models?"""
    _require_token(request)
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(f"{UPSTREAM}/api/tags")
        models = [item.get("name", "") for item in response.json().get("models", [])]
    except Exception as exc:  # noqa: BLE001 - report, never raise
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=503)
    return {"ok": True, "upstream": UPSTREAM, "models": models}


@app.get("/api/tags")
async def tags(request: Request):
    """Ollama-specific listing, kept so size/quantization stay visible."""
    _require_token(request)
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(f"{UPSTREAM}/api/tags")
    return Response(
        content=response.content,
        status_code=response.status_code,
        media_type="application/json",
    )


# --------------------------------------------------------------------------- #
# transparent /v1 passthrough
# --------------------------------------------------------------------------- #


def _wants_stream(raw: bytes) -> bool:
    if not raw:
        return False
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return False
    return bool(isinstance(payload, dict) and payload.get("stream"))


@app.api_route(
    "/v1/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
async def passthrough(path: str, request: Request):
    """Forward any ``/v1/*`` call verbatim, streaming included."""
    _require_token(request)

    url = f"{UPSTREAM}/v1/{path}"
    raw = await request.body()
    headers: dict[str, str] = {}
    content_type = request.headers.get("content-type")
    if content_type:
        headers["content-type"] = content_type

    client = httpx.AsyncClient(timeout=TIMEOUT)
    params = dict(request.query_params)

    if not _wants_stream(raw):
        try:
            response = await client.request(
                request.method, url, content=raw, params=params, headers=headers
            )
        finally:
            await client.aclose()
        return Response(
            content=response.content,
            status_code=response.status_code,
            media_type=response.headers.get("content-type", "application/json"),
        )

    stream_ctx = client.stream(request.method, url, content=raw, params=params, headers=headers)
    upstream = await stream_ctx.__aenter__()

    if upstream.status_code >= 400:
        body = await upstream.aread()
        await stream_ctx.__aexit__(None, None, None)
        await client.aclose()
        return Response(
            content=body,
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "application/json"),
        )

    async def relay():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await stream_ctx.__aexit__(None, None, None)
            await client.aclose()

    return StreamingResponse(
        relay(),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "text/event-stream"),
        headers={"cache-control": "no-cache", "x-accel-buffering": "no"},
    )


# --------------------------------------------------------------------------- #
# entrypoint
# --------------------------------------------------------------------------- #


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(prog="colab-agent-proxy", description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="allow an empty AGENT_TOKEN (only for loopback-only testing)",
    )
    args = parser.parse_args(argv)

    if not TOKEN and not args.insecure:
        sys.stderr.write(
            "refusing to start without AGENT_TOKEN.\n"
            "Set one (the Colab notebook generates it), or pass --insecure for loopback-only tests.\n"
        )
        return 2

    print(
        f"[proxy] listening on {args.host}:{args.port}  upstream={UPSTREAM}  "
        f"token={'set' if TOKEN else 'DISABLED'}  log={LOG_PATH}"
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
