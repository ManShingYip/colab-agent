"""Registry behaviour: arbitrary ids, clean separation of secrets, safe writes."""

from __future__ import annotations

import json

import pytest

from colab_agent.store import ConfigError, Registry, normalize_url, root_url


def test_normalize_url_adds_v1_only_when_path_is_empty():
    assert normalize_url("x.trycloudflare.com") == "https://x.trycloudflare.com/v1"
    assert normalize_url("https://h.example.com/") == "https://h.example.com/v1"
    assert normalize_url("https://h.example.com/v1/") == "https://h.example.com/v1"
    assert normalize_url("https://h.example.com/openai") == "https://h.example.com/openai"
    assert normalize_url("  ") == ""


def test_root_url_strips_only_trailing_v1():
    assert root_url("https://h/v1") == "https://h"
    assert root_url("https://h/openai/v1") == "https://h/openai"
    assert root_url("https://h") == "https://h"


def test_any_number_of_endpoints_with_any_names(tmp_path):
    registry = Registry(tmp_path)
    for name in ("laptop", "desktop", "borrowed-account"):
        registry.add(name, base_url=f"https://{name}.example.com", token=f"tok-{name}")
    registry.save()

    reloaded = Registry(tmp_path)
    assert sorted(reloaded.ids()) == ["borrowed-account", "desktop", "laptop"]
    assert reloaded.active() == "laptop"
    assert reloaded.token("desktop") == "tok-desktop"


def test_tokens_live_in_a_separate_file(tmp_path):
    registry = Registry(tmp_path)
    registry.add("a", base_url="https://a.example.com", token="super-secret")
    registry.save()

    registry_text = (tmp_path / "endpoints.json").read_text(encoding="utf-8")
    assert "super-secret" not in registry_text
    assert json.loads((tmp_path / "secrets.json").read_text(encoding="utf-8"))["tokens"]["a"] == (
        "super-secret"
    )


def test_duplicate_add_is_rejected(tmp_path):
    registry = Registry(tmp_path)
    registry.add("a", base_url="https://a.example.com")
    with pytest.raises(ConfigError):
        registry.add("a", base_url="https://b.example.com")


def test_remove_reassigns_active(tmp_path):
    registry = Registry(tmp_path)
    registry.add("a", base_url="https://a.example.com")
    registry.add("b", base_url="https://b.example.com")
    registry.set_active("a")
    registry.remove("a")
    assert registry.active() == "b"
    assert registry.token("a") == ""


def test_require_explains_missing_url(tmp_path):
    registry = Registry(tmp_path)
    registry.add("a")
    with pytest.raises(ConfigError) as excinfo:
        registry.require("a")
    assert "colab-agent set a" in str(excinfo.value)


def test_unknown_endpoint_message_lists_known_ids(tmp_path):
    registry = Registry(tmp_path)
    registry.add("known", base_url="https://k.example.com")
    with pytest.raises(ConfigError) as excinfo:
        registry.require("nope")
    assert "known" in str(excinfo.value)


def test_v1_inline_token_is_lifted(tmp_path):
    legacy = {
        "active": "acc1",
        "endpoints": {
            "acc1": {"base_url": "https://old.example.com", "token": "legacy-token", "model": ""}
        },
    }
    (tmp_path / "endpoints.json").write_text(json.dumps(legacy), encoding="utf-8")

    registry = Registry(tmp_path)
    assert registry.token("acc1") == "legacy-token"
    registry.save()

    assert "legacy-token" not in (tmp_path / "endpoints.json").read_text(encoding="utf-8")
    assert "legacy-token" in (tmp_path / "secrets.json").read_text(encoding="utf-8")


def test_broken_json_raises_config_error(tmp_path):
    (tmp_path / "endpoints.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError):
        Registry(tmp_path).endpoints()


def test_unknown_fields_are_ignored(tmp_path):
    payload = {
        "active": "a",
        "version": 99,
        "endpoints": {"a": {"base_url": "https://a.example.com", "future_field": "x"}},
    }
    (tmp_path / "endpoints.json").write_text(json.dumps(payload), encoding="utf-8")
    endpoint = Registry(tmp_path).require("a")
    assert endpoint.base_url == "https://a.example.com/v1"


def test_context_default_and_override(tmp_path):
    registry = Registry(tmp_path)
    registry.add("a", base_url="https://a.example.com")
    assert registry.get("a").context == 16384
    registry.update("a", context=8192)
    assert registry.get("a").context == 8192
