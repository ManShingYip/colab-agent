"""The ``colab-agent`` command line.

Everything a user touches lives here, and nothing here knows about a specific
home directory, a fixed number of accounts, a model tag, or an editor.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from datetime import date
from importlib import resources
from pathlib import Path

from . import __version__, paths
from .client import ChatError, chat, read_prompt_file
from .models import ModelLookupError, list_models, pick_default, resolve_model
from .probe import probe_all
from .render import FORMATS, render
from .store import DEFAULT_CONTEXT, ConfigError, Registry

SYSTEM_PROMPT = (
    "You are a senior software engineer. Answer with correct, runnable code. "
    "Keep explanations short and concrete. If the request is ambiguous, state "
    "your assumption in one line before the code."
)

EXIT_OK = 0
EXIT_FAIL = 1


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _streams() -> None:
    """Make box-drawing and CJK output survive a Windows console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8", errors="replace")


def _registry(args: argparse.Namespace) -> Registry:
    return Registry(paths.home(getattr(args, "home", None)))


def _mask(token: str) -> str:
    if not token:
        return "(none)"
    if len(token) <= 8:
        return "*" * len(token)
    return f"{'*' * 8}…{token[-4:]}"


def _table(rows: list[list[str]], headers: list[str]) -> str:
    widths = [len(title) for title in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    lines = ["  ".join(title.ljust(widths[i]) for i, title in enumerate(headers)).rstrip()]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())
    return "\n".join(lines)


def _load_presets() -> dict[str, object]:
    try:
        text = resources.files("colab_agent").joinpath("presets.json").read_text(encoding="utf-8")
        return json.loads(text)
    except (OSError, json.JSONDecodeError, ModuleNotFoundError):
        return {}


def _opencode_dir(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit).expanduser()
    candidates: list[Path] = [Path.home() / ".config" / "opencode"]
    for variable in ("XDG_CONFIG_HOME", "APPDATA"):
        value = os.environ.get(variable)
        if value:
            candidates.append(Path(value) / "opencode")
    for candidate in candidates:
        if (candidate / "opencode.jsonc").exists() or (candidate / "opencode.json").exists():
            return candidate
    return None


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def cmd_list(args: argparse.Namespace) -> int:
    registry = _registry(args)
    endpoints = registry.endpoints()
    if not endpoints:
        print(f"no endpoints yet. State directory: {registry.home}")
        print("Add one with: colab-agent add colab --url https://… --token …")
        return EXIT_OK

    rows: list[list[str]] = []
    for endpoint_id, endpoint in endpoints.items():
        mark = "*" if endpoint_id == registry.active() else " "
        rows.append(
            [
                f"{mark}{endpoint_id}",
                endpoint.base_url or "(no url)",
                endpoint.model or "(auto)",
                str(endpoint.context),
                endpoint.last_ok[-10:] if endpoint.last_ok else "-",
            ]
        )
    print(f"state: {registry.home}\n")
    print(_table(rows, ["ID", "BASE URL", "MODEL", "CONTEXT", "LAST OK"]))
    print("\n* = active")
    return EXIT_OK


def cmd_add(args: argparse.Namespace) -> int:
    registry = _registry(args)
    endpoint = registry.add(
        args.id,
        base_url=args.url,
        token=args.token,
        model=args.model,
        gpu=args.gpu,
        label=args.label,
        context=args.context,
    )
    registry.save()
    print(
        f"added {endpoint.id}: {endpoint.base_url or '(no url)'}  model={endpoint.model or '(auto)'}"
    )
    return EXIT_OK


def cmd_set(args: argparse.Namespace) -> int:
    registry = _registry(args)
    token = args.token
    if args.clear_token:
        token = ""
    registry.update(
        args.id,
        base_url=args.url,
        token=token,
        model=args.model,
        gpu=args.gpu,
        label=args.label,
        context=args.context,
    )
    if args.make_active:
        registry.set_active(args.id)
    registry.save()
    endpoint = registry.get(args.id)
    assert endpoint is not None
    print(f"{endpoint.id}: {endpoint.base_url or '(no url)'}  model={endpoint.model or '(auto)'}")
    if args.token:
        print("token stored in secrets.json (mode 600 where supported) — not in endpoints.json")
    return EXIT_OK


def cmd_rm(args: argparse.Namespace) -> int:
    registry = _registry(args)
    registry.remove(args.id)
    registry.save()
    print(f"removed {args.id}")
    return EXIT_OK


def cmd_use(args: argparse.Namespace) -> int:
    registry = _registry(args)
    registry.set_active(args.id)
    registry.save()
    endpoint = registry.get(args.id)
    assert endpoint is not None
    print(f"active = {args.id}  →  {endpoint.base_url or '(no url)'}")
    return EXIT_OK


def cmd_models(args: argparse.Namespace) -> int:
    registry = _registry(args)
    endpoint = registry.require(args.id)
    token = registry.token(endpoint.id)
    try:
        models = list_models(endpoint.base_url, token, timeout=args.timeout)
    except ModelLookupError as exc:
        raise ConfigError(f"{endpoint.id}: {exc}") from exc

    if args.json:
        print(json.dumps([model.to_dict() for model in models], indent=2, ensure_ascii=False))
        return EXIT_OK

    if not models:
        print(f"{endpoint.id} has no models yet.")
        print("In Colab: !ollama pull <model>")
        return EXIT_FAIL

    names = [model.name for model in models]
    current = resolve_model(endpoint.model, names) if endpoint.model else None
    rows = [
        [
            model.name,
            f"{model.size_gb:.1f}GB" if model.size_gb else "",
            model.parameter_size,
            model.quantization,
            "← current" if model.name == current else "",
        ]
        for model in models
    ]
    print(f"{endpoint.id} @ {endpoint.base_url}\n")
    print(_table(rows, ["MODEL", "SIZE", "PARAMS", "QUANT", ""]))
    print(f"\nswitch with: colab-agent set-model {endpoint.id} <model>")
    return EXIT_OK


def cmd_set_model(args: argparse.Namespace) -> int:
    registry = _registry(args)
    endpoint = registry.require(args.id)
    token = registry.token(endpoint.id)

    if args.model in ("", "auto", "-"):
        registry.update(endpoint.id, model="")
        registry.save()
        print(f"{endpoint.id} → auto (first model the host reports)")
        return EXIT_OK

    try:
        available = [
            model.name for model in list_models(endpoint.base_url, token, timeout=args.timeout)
        ]
    except ModelLookupError as exc:
        raise ConfigError(f"{endpoint.id}: {exc}") from exc

    chosen = resolve_model(args.model, available)
    if chosen is None:
        print(f"{endpoint.id} has no {args.model!r}. Available: {', '.join(available) or '(none)'}")
        print(f"Pull it first: !ollama pull {args.model}")
        return EXIT_FAIL

    registry.update(endpoint.id, model=chosen)
    registry.save()
    print(f"{endpoint.id} → {chosen} (takes effect on the next request)")
    return EXIT_OK


def cmd_probe(args: argparse.Namespace) -> int:
    registry = _registry(args)
    endpoints = registry.endpoints()
    if args.ids:
        missing = [name for name in args.ids if name not in endpoints]
        if missing:
            raise ConfigError(f"unknown endpoint(s): {', '.join(missing)}")
        endpoints = {name: endpoints[name] for name in args.ids}

    tokens = {name: registry.token(name) for name in endpoints}
    results = probe_all(endpoints, tokens, timeout=args.timeout)

    if args.json:
        print(json.dumps([result.to_dict() for result in results], indent=2, ensure_ascii=False))
    else:
        rows = [
            [
                ("*" if result.id == registry.active() else " ") + result.id,
                result.state,
                result.detail[:96],
            ]
            for result in results
        ]
        print(f"state: {registry.home}\n")
        print(_table(rows, ["ID", "STATE", "DETAIL"]))
        healthy_count = sum(1 for result in results if result.ok)
        print(f"\nusable: {healthy_count}/{len(results)}   (* = active)")
        if healthy_count < len(results):
            print("UNREACHABLE → re-run the notebook's last cell; the URL changed")
            print("TOKEN_BAD   → paste the token Colab printed")
            print("NOT_FOUND   → wrong port, or the URL lost /v1")

    if args.update:
        for result in results:
            registry.record_probe(result.id, result.ok, f"{result.state}: {result.detail}")
        registry.save()
        if not args.json:
            print("recorded in endpoints.json")

    healthy_ids = [result.id for result in results if result.ok]
    active_ok = registry.active() in healthy_ids
    if not active_ok and healthy_ids and not args.json:
        print(f"hint: active is down; `colab-agent use {healthy_ids[0]}`")
    return EXIT_OK if healthy_ids else EXIT_FAIL


def cmd_sync(args: argparse.Namespace) -> int:
    registry = _registry(args)
    endpoint = registry.require(args.id)
    token = registry.token(endpoint.id)
    model = args.model or endpoint.model

    if not model:
        try:
            available = [item.name for item in list_models(endpoint.base_url, token, timeout=15)]
            model = pick_default(available)
        except ModelLookupError:
            model = ""
    if not model:
        print(
            "warning: no model selected yet; the generated config has a placeholder",
            file=sys.stderr,
        )

    api_key_expr = ""
    if args.format == "opencode":
        directory = _opencode_dir(args.opencode_dir)
        if directory is not None:
            secrets_dir = directory / "secrets"
            secrets_dir.mkdir(parents=True, exist_ok=True)
            key_file = secrets_dir / "colab.key"
            key_file.write_text((token or "ollama") + "\n", encoding="utf-8")
            if os.name != "nt":
                with contextlib.suppress(OSError):
                    key_file.chmod(0o600)
            api_key_expr = "{file:./secrets/colab.key}"
            print(f"wrote {key_file} (referenced as {api_key_expr})", file=sys.stderr)
        else:
            print(
                "could not find an opencode config directory; "
                "pass --opencode-dir or the token is inlined in the output",
                file=sys.stderr,
            )

    text = render(args.format, endpoint, token, model, api_key_expr=api_key_expr)

    if args.output:
        target = Path(args.output).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {target}")
    else:
        print(text)

    if args.format == "opencode":
        print(
            "\nMerge the `provider` block into opencode.jsonc, then restart opencode.",
            file=sys.stderr,
        )
    return EXIT_OK


def cmd_presets(args: argparse.Namespace) -> int:
    data = _load_presets()
    gpus = data.get("gpus") or []
    if not gpus:
        print("no presets shipped with this build")
        return EXIT_OK

    rows = [
        [
            str(item.get("gpu", "")),
            f"{item.get('vram_gb', '')}GB",
            str(item.get("model", "")),
            f"{item.get('size_gb', '')}GB",
            str(item.get("pull", "—")),
            f"{item.get('pull_size_gb', '')}GB" if item.get("pull_size_gb") else "",
            str(item.get("context", "")),
            str(item.get("note", "")),
        ]
        for item in gpus
    ]
    print(
        _table(
            rows,
            ["GPU", "VRAM", "MODEL", "SIZE", "PULLABLE (single file)", "PULL SIZE", "CTX", "NOTE"],
        )
    )

    checked = data.get("checked_at")
    if isinstance(checked, str):
        try:
            age = (date.today() - date.fromisoformat(checked)).days
        except ValueError:
            age = 0
        limit = int(data.get("stale_after_days", 180) or 180)
        print(f"\nchecked: {checked} ({age} days ago)")
        if age > limit:
            print(
                f"warning: older than {limit} days. Model tags change; "
                "verify with `colab-agent models` before trusting this table."
            )
    caveats = data.get("caveats") or []
    if caveats:
        print("\nverified caveats:")
        for caveat in caveats:
            print(f"- {caveat}")

    print("These entries are data in presets.json, not compiled-in defaults.")
    return EXIT_OK


def cmd_doctor(args: argparse.Namespace) -> int:
    registry = _registry(args)
    resolved = paths.home(args.home)
    source = (
        "--home"
        if args.home
        else (paths.ENV_HOME + " (env)" if os.environ.get(paths.ENV_HOME) else "platform default")
    )

    print(f"colab-agent {__version__} | python {sys.version.split()[0]} | {sys.platform}")
    print(f"state dir : {resolved}")
    print(f"resolved  : {source}")
    print(
        f"registry  : {registry.path}  {'exists' if registry.path.exists() else 'missing (will be created)'}"
    )
    print(
        f"secrets   : {registry.secrets_path}  {'exists' if registry.secrets_path.exists() else 'missing'}"
    )

    if registry.secrets_path.exists() and os.name != "nt":
        mode = registry.secrets_path.stat().st_mode & 0o777
        print(
            f"secrets mode: {oct(mode)}  {'ok' if mode & 0o077 == 0 else 'WARNING: readable by other users'}"
        )
        if mode & 0o077:
            print(f"  fix with: chmod 600 {registry.secrets_path}")

    try:
        endpoints = registry.endpoints()
    except ConfigError as exc:
        print(f"\nregistry error: {exc}")
        return EXIT_FAIL

    if not endpoints:
        print("\nno endpoints configured yet")
        return EXIT_OK

    rows = [
        [
            ("*" if key == registry.active() else " ") + key,
            endpoint.base_url or "(no url)",
            endpoint.model or "(auto)",
            _mask(registry.token(key)),
        ]
        for key, endpoint in endpoints.items()
    ]
    print()
    print(_table(rows, ["ID", "BASE URL", "MODEL", "TOKEN"]))
    print("\n* = active")

    proxy_installed = all(_module_available(name) for name in ("fastapi", "uvicorn", "httpx"))
    status = "installed" if proxy_installed else 'missing — pip install "colab-agent[proxy]"'
    print(f"\nproxy dependencies (fastapi/uvicorn/httpx): {status}")
    return EXIT_OK


def _module_available(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def cmd_ask(args: argparse.Namespace) -> int:
    registry = _registry(args)
    endpoint = registry.require(args.endpoint)
    token = registry.token(endpoint.id)
    model = args.model or endpoint.model

    if not model:
        try:
            model = pick_default(
                [item.name for item in list_models(endpoint.base_url, token, timeout=15)]
            )
        except ModelLookupError as exc:
            raise ConfigError(f"{endpoint.id}: {exc}") from exc

    prompt = args.prompt
    if args.file:
        code = read_prompt_file(args.file)
        prompt = f"File `{Path(args.file).name}`:\n```\n{code}\n```\n\n{prompt}"
    if not prompt:
        raise ConfigError("nothing to ask — pass a question, or --file plus a question")

    messages = [
        {"role": "system", "content": args.system or SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    print(f"[{endpoint.id}] {model} @ {endpoint.base_url}\n", flush=True)
    try:
        if args.no_stream:
            print(chat(endpoint.base_url, token, model, messages, args.temperature, stream=False))
        else:
            chat(
                endpoint.base_url,
                token,
                model,
                messages,
                args.temperature,
                stream=True,
                on_delta=lambda text: print(text, end="", flush=True),
            )
            print()
    except ChatError as exc:
        raise ConfigError(str(exc)) from exc
    return EXIT_OK


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="colab-agent",
        description="Named, token-protected, OpenAI-compatible endpoints for a Colab GPU.",
        epilog="Docs: README.md · Formats: " + ", ".join(FORMATS),
    )
    parser.add_argument("--version", action="version", version=f"colab-agent {__version__}")
    parser.add_argument(
        "--home",
        metavar="DIR",
        help=f"state directory (default: ${paths.ENV_HOME} or the platform config dir)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="show every endpoint").set_defaults(func=cmd_list)

    add = sub.add_parser("add", help="register a new endpoint")
    add.add_argument("id")
    _endpoint_options(add)
    add.set_defaults(func=cmd_add)

    update = sub.add_parser("set", help="change an existing endpoint")
    update.add_argument("id")
    _endpoint_options(update)
    update.add_argument("--make-active", action="store_true")
    update.add_argument("--clear-token", action="store_true")
    update.set_defaults(func=cmd_set)

    rm = sub.add_parser("rm", help="forget an endpoint")
    rm.add_argument("id")
    rm.set_defaults(func=cmd_rm)

    use = sub.add_parser("use", help="choose the default endpoint")
    use.add_argument("id")
    use.set_defaults(func=cmd_use)

    models = sub.add_parser("models", help="ask the host which models it has")
    models.add_argument("id", nargs="?")
    models.add_argument("--json", action="store_true")
    models.add_argument("--timeout", type=float, default=20.0)
    models.set_defaults(func=cmd_models)

    set_model = sub.add_parser("set-model", help="switch model without restarting Colab")
    set_model.add_argument("id")
    set_model.add_argument("model", help="exact tag; 'auto' to clear")
    set_model.add_argument("--timeout", type=float, default=20.0)
    set_model.set_defaults(func=cmd_set_model)

    probe = sub.add_parser("probe", help="check liveness and name the failure")
    probe.add_argument("ids", nargs="*")
    probe.add_argument("--update", action="store_true", help="store results in endpoints.json")
    probe.add_argument("--json", action="store_true")
    probe.add_argument("--timeout", type=float, default=15.0)
    probe.set_defaults(func=cmd_probe)

    sync = sub.add_parser("sync", help="render a config for your editor or gateway")
    sync.add_argument("--format", "-f", choices=FORMATS, default="env")
    sync.add_argument("--id", help="endpoint to render (default: active)")
    sync.add_argument("--model", help="override the model name in the output")
    sync.add_argument("--output", "-o", help="write to this file instead of stdout")
    sync.add_argument("--opencode-dir", help="opencode config directory (auto-detected by default)")
    sync.set_defaults(func=cmd_sync)

    sub.add_parser("presets", help="GPU → model suggestions (data, not code)").set_defaults(
        func=cmd_presets
    )
    sub.add_parser("doctor", help="show resolved paths, permissions, and state").set_defaults(
        func=cmd_doctor
    )

    ask = sub.add_parser("ask", help="one-shot prompt against the active endpoint")
    ask.add_argument("prompt", nargs="?", default="")
    ask.add_argument("--file", "-f", help="include a file in the prompt")
    ask.add_argument("--endpoint", "-e", help="endpoint id (default: active)")
    ask.add_argument("--model", "-m")
    ask.add_argument("--system")
    ask.add_argument("--temperature", type=float, default=0.2)
    ask.add_argument("--no-stream", action="store_true")
    ask.set_defaults(func=cmd_ask)

    return parser


def _endpoint_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--url", help="base URL as printed by the notebook")
    parser.add_argument("--token", help="bearer token (stored in secrets.json)")
    parser.add_argument("--model", help="model tag; omit to auto-pick")
    parser.add_argument("--gpu", help="free-form label, e.g. L4")
    parser.add_argument("--label", help="human-readable name")
    parser.add_argument(
        "--context", type=int, default=None, help=f"context window (default {DEFAULT_CONTEXT})"
    )


def main(argv: list[str] | None = None) -> int:
    _streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, ValueError, ModelLookupError, ChatError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
