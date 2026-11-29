"""The probe must name the failure, not just fail."""

from __future__ import annotations

import socket

from colab_agent.probe import (
    MODEL_MISSING,
    OK,
    TOKEN_BAD,
    UNREACHABLE,
    UNSET,
    probe_endpoint,
)
from colab_agent.store import Endpoint
from stubs import TOKEN, running_server


def test_unset_endpoint():
    result = probe_endpoint(Endpoint(id="x"))
    assert result.state == UNSET
    assert not result.ok


def test_healthy_endpoint():
    with running_server() as (base, _root):
        endpoint = Endpoint(id="a", base_url=base, model="devstral:24b")
        result = probe_endpoint(endpoint, TOKEN)
    assert result.state == OK
    assert result.ok
    assert "devstral:24b" in result.models


def test_wrong_token_is_reported_as_token_bad():
    with running_server() as (base, _root):
        result = probe_endpoint(Endpoint(id="a", base_url=base), "nope")
    assert result.state == TOKEN_BAD


def test_missing_model_is_distinguished_from_dead_tunnel():
    with running_server() as (base, _root):
        endpoint = Endpoint(id="a", base_url=base, model="not-pulled:1b")
        result = probe_endpoint(endpoint, TOKEN)
    assert result.state == MODEL_MISSING
    assert "not-pulled" in result.detail


def test_bare_family_name_counts_as_present():
    with running_server() as (base, _root):
        endpoint = Endpoint(id="a", base_url=base, model="devstral")
        result = probe_endpoint(endpoint, TOKEN)
    assert result.state == OK


def _closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_dead_tunnel_is_unreachable():
    endpoint = Endpoint(id="a", base_url=f"http://127.0.0.1:{_closed_port()}/v1")
    result = probe_endpoint(endpoint, TOKEN, timeout=0.5)
    assert result.state == UNREACHABLE


def test_probe_all_handles_mixed_endpoints():
    from colab_agent.probe import probe_all

    with running_server() as (base, _root):
        endpoints = {
            "good": Endpoint(id="good", base_url=base),
            "empty": Endpoint(id="empty"),
        }
        results = probe_all(endpoints, {"good": TOKEN}, timeout=2)
    assert {result.id: result.state for result in results}["empty"] == UNSET
    assert {result.id: result.state for result in results}["good"] == OK
