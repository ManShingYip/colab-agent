"""Persistence for the endpoint registry and its secrets.

Two files, on purpose:

``endpoints.json``
    Non-secret state: names, URLs, model choices, last probe results. Safe to
    read, diff, or copy between machines.

``secrets.json``
    Bearer tokens only, mode ``0600`` on POSIX. Kept separate so that pasting
    ``endpoints.json`` into an issue never leaks a token.

Schema (v2)::

    {
      "version": 2,
      "active": "colab",
      "endpoints": {
        "colab": {"base_url": "...", "model": "", "context": 16384, ...}
      }
    }

    {
      "version": 1,
      "tokens": {"colab": "..."}
    }

A v1 file (token stored inline, no ``version`` key) is still readable — the
inline token is lifted into ``secrets.json`` the next time the registry is
saved.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

SCHEMA_VERSION = 2
SECRETS_VERSION = 1
DEFAULT_CONTEXT = 16384

REGISTRY_FILENAME = "endpoints.json"
SECRETS_FILENAME = "secrets.json"


class ConfigError(RuntimeError):
    """A config file could not be read, parsed, or written."""


def utcnow() -> str:
    """Timestamp used in every file this project writes."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_url(url: str) -> str:
    """Make a hand-pasted URL usable, without assuming a fixed layout.

    * whitespace and trailing ``/`` are stripped
    * a scheme is added when missing (``x.trycloudflare.com`` → ``https://…``)
    * ``/v1`` is appended **only** when the URL has no path at all

    Keeping the third rule narrow matters: a gateway mounted at ``/openai`` or
    ``/api/v1`` should be left alone instead of being rewritten into
    ``/openai/v1``.
    """
    raw = (url or "").strip().rstrip("/")
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    if parts.path in ("", "/"):
        parts = parts._replace(path="/v1")
    return urlunsplit(parts).rstrip("/")


def root_url(base_url: str) -> str:
    """Strip a trailing ``/v1`` so root-level paths (``/health``) can be built."""
    clean = (base_url or "").rstrip("/")
    return clean[: -len("/v1")] if clean.endswith("/v1") else clean


@dataclass
class Endpoint:
    """One named remote runtime."""

    id: str
    base_url: str = ""
    model: str = ""
    gpu: str = ""
    label: str = ""
    context: int = DEFAULT_CONTEXT
    updated_at: str = ""
    last_ok: str = ""
    last_error: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    @property
    def root(self) -> str:
        return root_url(self.base_url)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, endpoint_id: str, raw: dict[str, Any]) -> Endpoint:
        known = {item.name for item in fields(cls)} - {"id"}
        clean: dict[str, Any] = {"id": endpoint_id}
        for key in known:
            value = raw.get(key)
            if value is None:
                continue
            if key == "context":
                try:
                    clean[key] = int(value)
                except (TypeError, ValueError):
                    clean[key] = DEFAULT_CONTEXT
            else:
                clean[key] = str(value)
        endpoint = cls(**clean)
        if endpoint.base_url:
            endpoint.base_url = normalize_url(endpoint.base_url)
        return endpoint


def _atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    """Write next to the target, then replace — no half-written config files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # delete=False: the file is renamed into place below, not closed and removed.
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115
        "w",
        encoding="utf-8",
        newline="\n",
        dir=str(path.parent),
        prefix=path.name + ".",
        suffix=".tmp",
        delete=False,
    )
    try:
        with handle:
            handle.write(text)
        if mode is not None and os.name != "nt":
            os.chmod(handle.name, mode)
        os.replace(handle.name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(handle.name)
        raise


class Registry:
    """Read/write access to one state directory."""

    def __init__(self, home: Path) -> None:
        self.home = Path(home)
        self.path = self.home / REGISTRY_FILENAME
        self.secrets_path = self.home / SECRETS_FILENAME
        self._doc: dict[str, Any] | None = None
        self._secrets: dict[str, Any] | None = None
        self._dirty = False

    # ---------------- loading ----------------

    def _read_json(self, path: Path) -> dict[str, Any]:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise ConfigError(f"cannot read {path}: {exc}") from exc
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ConfigError(f"{path} must contain a JSON object")
        return parsed

    @property
    def doc(self) -> dict[str, Any]:
        if self._doc is None:
            raw = self._read_json(self.path)
            endpoints_raw = raw.get("endpoints") or {}
            if not isinstance(endpoints_raw, dict):
                raise ConfigError(f"{self.path}: 'endpoints' must be an object")
            endpoints = {
                endpoint_id: Endpoint.from_dict(endpoint_id, value)
                for endpoint_id, value in endpoints_raw.items()
                if isinstance(value, dict)
            }
            # Lift v1 inline tokens out of the registry and into secrets.
            lifted: dict[str, str] = {}
            for endpoint_id, value in endpoints_raw.items():
                token = value.get("token") if isinstance(value, dict) else None
                if token:
                    lifted[endpoint_id] = str(token)
                    self._dirty = True
            self._doc = {
                "version": SCHEMA_VERSION,
                "active": str(raw.get("active") or ""),
                "endpoints": endpoints,
            }
            if lifted:
                secrets = self._secrets_doc()
                for endpoint_id, token in lifted.items():
                    secrets.setdefault(endpoint_id, token)
        return self._doc

    def _secrets_doc(self) -> dict[str, str]:
        if self._secrets is None:
            raw = self._read_json(self.secrets_path)
            tokens = raw.get("tokens") if isinstance(raw, dict) else None
            if not isinstance(tokens, dict):
                tokens = {key: value for key, value in raw.items() if isinstance(value, str)}
            self._secrets = {str(key): str(value) for key, value in tokens.items() if value}
        return self._secrets

    # ---------------- queries ----------------

    def endpoints(self) -> dict[str, Endpoint]:
        return dict(self.doc["endpoints"])

    def ids(self) -> Iterable[str]:
        return list(self.doc["endpoints"].keys())

    def __len__(self) -> int:
        return len(self.doc["endpoints"])

    def get(self, endpoint_id: str) -> Endpoint | None:
        return self.doc["endpoints"].get(endpoint_id)

    def require(self, endpoint_id: str | None = None) -> Endpoint:
        """Return a configured endpoint or explain exactly what to do next."""
        name = endpoint_id or self.active()
        if name:
            endpoint = self.get(name)
            if endpoint is None:
                listed = ", ".join(self.ids()) or "(none)"
                raise ConfigError(f"unknown endpoint {name!r}. Known: {listed}")
            if not endpoint.configured:
                raise ConfigError(
                    f"{name} has no URL yet.\n"
                    f"Run the Colab notebook, then:\n"
                    f"  colab-agent set {name} --url https://… --token <TOKEN>"
                )
            return endpoint

        for candidate in self.doc["endpoints"].values():
            if candidate.configured:
                return candidate
        raise ConfigError(
            "no endpoint has a URL yet.\nRun the Colab notebook and copy the command it prints."
        )

    def active(self) -> str:
        return self.doc.get("active") or ""

    def token(self, endpoint_id: str) -> str:
        if self._doc is None:
            # Loading the registry is what lifts v1 inline tokens into secrets.
            self.doc  # noqa: B018
        return self._secrets_doc().get(endpoint_id, "")

    # ---------------- mutations ----------------

    def save(self) -> None:
        doc = self.doc
        payload = {
            "version": SCHEMA_VERSION,
            "active": doc["active"],
            "endpoints": {key: endpoint.to_dict() for key, endpoint in doc["endpoints"].items()},
        }
        _atomic_write(self.path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

        secrets = self._secrets_doc()
        if secrets or self.secrets_path.exists():
            body = {"version": SECRETS_VERSION, "tokens": secrets}
            _atomic_write(
                self.secrets_path,
                json.dumps(body, indent=2, ensure_ascii=False) + "\n",
                mode=0o600,
            )
        self._dirty = False

    def add(self, endpoint_id: str, **changes: Any) -> Endpoint:
        if endpoint_id in self.doc["endpoints"]:
            raise ConfigError(f"endpoint {endpoint_id!r} already exists (use `set` to change it)")
        endpoint = Endpoint(id=endpoint_id)
        self.doc["endpoints"][endpoint_id] = endpoint
        self.update(endpoint_id, **changes)
        if not self.doc["active"] or self.get(self.doc["active"]) is None:
            self.doc["active"] = endpoint_id
        return self.get(endpoint_id)  # type: ignore[return-value]

    def update(self, endpoint_id: str, **changes: Any) -> Endpoint:
        endpoint = self.get(endpoint_id)
        if endpoint is None:
            raise ConfigError(f"unknown endpoint {endpoint_id!r}")
        token = changes.pop("token", None)
        if changes.get("base_url") is not None:
            endpoint.base_url = normalize_url(str(changes.pop("base_url")))
        elif "base_url" in changes:
            changes.pop("base_url")
        for key, value in changes.items():
            if value is None:
                continue
            if key == "context":
                endpoint.context = int(value)
            elif hasattr(endpoint, key):
                setattr(endpoint, key, str(value))
        endpoint.updated_at = utcnow()
        if token is not None:
            tokens = self._secrets_doc()
            if str(token).strip():
                tokens[endpoint_id] = str(token).strip()
            else:
                tokens.pop(endpoint_id, None)
        return endpoint

    def remove(self, endpoint_id: str) -> None:
        if self.doc["endpoints"].pop(endpoint_id, None) is None:
            raise ConfigError(f"unknown endpoint {endpoint_id!r}")
        self._secrets_doc().pop(endpoint_id, None)
        if self.doc["active"] == endpoint_id:
            remaining = list(self.doc["endpoints"])
            self.doc["active"] = remaining[0] if remaining else ""

    def set_active(self, endpoint_id: str) -> None:
        if self.get(endpoint_id) is None:
            raise ConfigError(f"unknown endpoint {endpoint_id!r}")
        self.doc["active"] = endpoint_id

    def record_probe(self, endpoint_id: str, ok: bool, message: str) -> None:
        endpoint = self.get(endpoint_id)
        if endpoint is None:
            return
        if ok:
            endpoint.last_ok = utcnow()
            endpoint.last_error = ""
        else:
            endpoint.last_error = message
