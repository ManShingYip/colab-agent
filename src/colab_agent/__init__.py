"""colab-agent — ephemeral GPU endpoints, made boring.

A Google Colab runtime gives you a GPU, a fresh URL on every restart, and
nothing else. ``colab-agent`` adds the three missing pieces:

* a token-protected proxy that runs *inside* Colab, so the public tunnel never
  exposes a bare, unauthenticated model server;
* a local registry of named endpoints, so a new URL is one command away
  instead of an editor config edit;
* a probe that tells you *which* of the four usual failures you hit
  (unreachable / bad token / wrong URL / model not pulled).

Nothing here is tied to a particular operating system, home directory, port,
model name, or editor.
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["__version__"]
