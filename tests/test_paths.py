"""Path resolution must be predictable and free of magic directories."""

from __future__ import annotations

import os
import pathlib

from colab_agent import paths


def test_explicit_override_wins(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "from-env"))
    assert paths.home(str(tmp_path / "explicit")) == (tmp_path / "explicit").resolve()


def test_env_var_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "from-env"))
    assert paths.home() == (tmp_path / "from-env").resolve()


def test_env_var_expands_user_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv(paths.ENV_HOME, "~/nested/config")
    assert paths.home() == (tmp_path / "nested" / "config").resolve()


def test_default_is_under_a_platform_config_directory(monkeypatch):
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    resolved = paths.platform_default()
    assert resolved.name == paths.APP_DIR_NAME
    # Never the bare home directory: writing endpoints.json into ~ would be rude.
    assert resolved != pathlib.Path.home().resolve()
    assert len(resolved.parts) > len(pathlib.Path.home().parts)


def test_no_implicit_legacy_directory(monkeypatch):
    """A fresh install must not silently adopt ~/.colab-agent."""
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    assert paths.platform_default().name != ".colab-agent"


def test_ensure_home_creates_directory(tmp_path):
    target = tmp_path / "a" / "b"
    assert paths.ensure_home(target) == target
    assert target.is_dir()


def test_env_home_with_windows_style_separators(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "win" / "style"))
    assert paths.home() == (tmp_path / "win" / "style").resolve()
    assert os.sep in str(paths.home())
