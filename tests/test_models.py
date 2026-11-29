"""Model discovery and the safety rule around ambiguous tags."""

from __future__ import annotations

import pytest

from colab_agent.models import ModelInfo, list_models, pick_default, resolve_model
from stubs import TOKEN, running_server


def test_resolve_exact_tag():
    assert resolve_model("gpt-oss:120b", ["gpt-oss:20b", "gpt-oss:120b"]) == "gpt-oss:120b"


def test_resolve_bare_family_when_unique():
    assert resolve_model("devstral", ["devstral:24b", "qwen3.8:27b"]) == "devstral:24b"


def test_resolve_ambiguous_family_returns_none():
    assert resolve_model("llama", ["llama3:8b", "llama3:70b"]) is None


def test_resolve_never_downgrades_an_explicit_tag():
    # gpt-oss:120b must not become gpt-oss:20b just because the family matches.
    assert resolve_model("gpt-oss:120b", ["gpt-oss:20b"]) is None


def test_resolve_unknown_returns_none():
    assert resolve_model("nope:1b", ["devstral:24b"]) is None


def test_resolve_empty_request():
    assert resolve_model("", ["a"]) is None


def test_pick_default_prefers_tagged():
    assert pick_default(["weird", "devstral:24b"]) == "devstral:24b"
    assert pick_default([]) == ""


def test_list_models_reads_ollama_tags():
    with running_server() as (base, _root):
        models = list_models(base, TOKEN)
    assert [model.name for model in models] == ["qwen3.8:27b", "devstral:24b"]
    assert models[0].size_gb == 18.0
    assert models[0].parameter_size == "27B"


def test_list_models_falls_back_to_v1_models():
    # A non-Ollama host (llama.cpp, LM Studio, a remote gateway) has no /api/tags.
    with running_server(tags_status=404) as (base, _root):
        models = list_models(base, TOKEN)
    assert [model.name for model in models] == ["qwen3.8:27b", "devstral:24b"]
    assert models[0].size_bytes == 0
    assert isinstance(models[0], ModelInfo)


def test_list_models_rejects_bad_token():
    from colab_agent.models import ModelLookupError

    with running_server() as (base, _root), pytest.raises(ModelLookupError):
        list_models(base, "wrong-token", timeout=2)
