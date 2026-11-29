"""Where colab-agent keeps its files — on any OS, without a hard-coded path.

Resolution order (first wins):

1. an explicit override (``--home`` / ``Registry(home=...)``)
2. the ``COLAB_AGENT_HOME`` environment variable
3. the platform's per-user config directory:

   =========  =========================================================
   Windows    ``%APPDATA%\\colab-agent``
   macOS      ``~/Library/Application Support/colab-agent``
   Linux/*    ``$XDG_CONFIG_HOME/colab-agent`` or ``~/.config/colab-agent``
   =========  =========================================================

There is deliberately **no** implicit fallback to ``~/.colab-agent``: a fresh
install should never inherit somebody else's registry. If you want to point at
an existing directory, set ``COLAB_AGENT_HOME`` explicitly.
"""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path
from typing import Union

ENV_HOME = "COLAB_AGENT_HOME"
APP_DIR_NAME = "colab-agent"

PathLike = Union[str, "os.PathLike[str]"]


def platform_default() -> Path:
    """The conventional per-user config directory for this platform."""
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / APP_DIR_NAME
        return Path.home() / "AppData" / "Roaming" / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / APP_DIR_NAME
    return Path.home() / ".config" / APP_DIR_NAME


def home(override: PathLike | None = None) -> Path:
    """Resolve the state directory, expanding ``~`` and environment vars."""
    if override:
        return Path(os.path.expandvars(str(override))).expanduser().resolve()
    env_value = os.environ.get(ENV_HOME)
    if env_value:
        return Path(os.path.expandvars(env_value)).expanduser().resolve()
    return platform_default().resolve()


def ensure_home(directory: Path) -> Path:
    """Create the state directory with owner-only permissions where possible."""
    directory.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        with contextlib.suppress(OSError):
            directory.chmod(0o700)
    return directory
