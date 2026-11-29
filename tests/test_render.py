"""Every renderer must be a pure, correct function of the endpoint."""

from __future__ import annotations

import json

import pytest

from colab_agent.render import FORMATS, render
from colab_agent.store import Endpoint


def endpoint(**kwargs) -> Endpoint:
    base = dict(
        id="lab", base_url="https://abc.trycloudflare.com/v1", model="devstral:24b", context=8192
    )
    base.update(kwargs)
    return Endpoint(**base)


def test_all_formats_are_registered():
    assert set(FORMATS) == {"opencode", "cline", "continue", "litellm", "env", "curl", "json"}


@pytest.mark.parametrize("fmt", [fmt for fmt in FORMATS if fmt != "opencode"])
def test_formats_include_url_and_model(fmt):
    text = render(fmt, endpoint(), "tok", "devstral:24b")
    assert "https://abc.trycloudflare.com/v1" in text
    assert "devstral:24b" in text


def test_opencode_is_valid_json_with_provider_block():
    payload = json.loads(render("opencode", endpoint(), "tok", "devstral:24b"))
    provider = payload["provider"]["colab"]
    assert provider["options"]["baseURL"] == "https://abc.trycloudflare.com/v1"
    assert provider["options"]["apiKey"] == "tok"


def test_opencode_can_reference_a_secret_file():
    payload = json.loads(
        render(
            "opencode", endpoint(), "tok", "devstral:24b", api_key_expr="{file:./secrets/colab.key}"
        )
    )
    assert payload["provider"]["colab"]["options"]["apiKey"] == "{file:./secrets/colab.key}"


def test_opencode_threads_the_context_window_through():
    payload = json.loads(render("opencode", endpoint(context=32768), "tok", "m"))
    limits = payload["provider"]["colab"]["models"]["m"]["limit"]
    assert limits["context"] == 32768
    assert limits["output"] == 16384


def test_env_block_covers_both_shells():
    text = render("env", endpoint(), "tok", "m")
    assert "export OPENAI_BASE_URL" in text
    assert "$env:OPENAI_BASE_URL" in text


def test_curl_is_runnable():
    text = render("curl", endpoint(), "tok", "m")
    assert text.startswith("curl")
    assert "authorization: Bearer tok" in text


def test_json_format_is_machine_readable():
    payload = json.loads(render("json", endpoint(), "tok", "m"))
    assert payload == {
        "id": "lab",
        "base_url": "https://abc.trycloudflare.com/v1",
        "token": "tok",
        "model": "m",
        "context": 8192,
        "gpu": "",
    }


def test_unknown_format_raises():
    with pytest.raises(ValueError):
        render("notepad", endpoint(), "tok", "m")
