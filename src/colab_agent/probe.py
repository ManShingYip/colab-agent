"""Health probing that names the failure instead of raising a stack trace.

Four things go wrong with an ephemeral GPU endpoint, and they look identical
from inside an editor:

======================  ======================================================
``UNREACHABLE``         the runtime died, the tunnel closed, or the port is
                        not forwarded; the URL may be a day old
``TOKEN_BAD``           the tunnel is up but the bearer token is stale
``NOT_FOUND``           the URL points at the wrong port or lost its path
``MODEL_MISSING``       the host is fine, the model was never pulled
======================  ======================================================

Distinguishing them is the whole point: each one has a different fix.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .models import list_models
from .store import Endpoint

OK = "OK"
UNSET = "UNSET"
UNREACHABLE = "UNREACHABLE"
TOKEN_BAD = "TOKEN_BAD"
NOT_FOUND = "NOT_FOUND"
MODEL_MISSING = "MODEL_MISSING"
HTTP_ERROR = "HTTP_ERROR"

STATES = (OK, UNSET, UNREACHABLE, TOKEN_BAD, NOT_FOUND, MODEL_MISSING, HTTP_ERROR)


@dataclass
class ProbeResult:
    id: str
    state: str
    detail: str = ""
    models: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.state == OK

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "state": self.state,
            "detail": self.detail,
            "models": self.models,
        }


def _auth(token: str) -> str:
    return f"Bearer {token or 'ollama'}"


def _http_get(url: str, token: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"authorization": _auth(token)})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def probe_endpoint(endpoint: Endpoint, token: str = "", timeout: float = 15.0) -> ProbeResult:
    """Ask one endpoint whether it is alive, authorised, and holding the model."""
    if not endpoint.configured:
        return ProbeResult(endpoint.id, UNSET, "no URL configured yet")

    # /health is richer, but a plain OpenAI-compatible host may not have it.
    health_error: ProbeResult | None = None
    try:
        raw = _http_get(f"{endpoint.root}/health", token, timeout)
        payload = json.loads(raw.decode("utf-8"))
        if isinstance(payload, dict) and payload.get("ok") is False:
            return ProbeResult(
                endpoint.id, UNREACHABLE, str(payload.get("error") or "upstream down")
            )
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return ProbeResult(
                endpoint.id, TOKEN_BAD, "token rejected — paste the token Colab printed"
            )
        if exc.code not in (404, 405):
            health_error = ProbeResult(endpoint.id, HTTP_ERROR, f"/health returned HTTP {exc.code}")
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return ProbeResult(
            endpoint.id,
            UNREACHABLE,
            f"runtime/tunnel down ({reason}) — the URL probably changed",
        )
    except ValueError:
        health_error = ProbeResult(endpoint.id, HTTP_ERROR, "/health did not return JSON")

    try:
        models = [item.name for item in list_models(endpoint.base_url, token, timeout)]
    except Exception as exc:  # noqa: BLE001 - any failure means "not usable"
        if health_error is not None:
            return health_error
        return ProbeResult(endpoint.id, NOT_FOUND, f"no model list at this URL ({exc})")

    if not models:
        return ProbeResult(endpoint.id, MODEL_MISSING, "host is up but has no models")

    wanted = endpoint.model.strip()
    if wanted:
        from .models import resolve_model

        if resolve_model(wanted, models) is None:
            return ProbeResult(
                endpoint.id,
                MODEL_MISSING,
                f"wanted {wanted}, host has {', '.join(models)}",
                models,
            )

    return ProbeResult(endpoint.id, OK, ", ".join(models), models)


def probe_all(
    endpoints: dict[str, Endpoint], tokens: dict[str, str], timeout: float = 15.0
) -> list[ProbeResult]:
    """Probe every endpoint in parallel — a dead tunnel takes the full timeout."""
    if not endpoints:
        return []
    with ThreadPoolExecutor(max_workers=min(len(endpoints), 8)) as pool:
        return list(
            pool.map(
                lambda item: probe_endpoint(item[1], tokens.get(item[0], ""), timeout),
                endpoints.items(),
            )
        )
