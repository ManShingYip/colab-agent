"""The stdlib chat client, including real SSE streaming."""

from __future__ import annotations

import pytest

from colab_agent.client import ChatError, chat, read_prompt_file
from stubs import TOKEN, running_server


def test_streaming_collects_deltas():
    pieces = []
    with running_server() as (base, _root):
        text = chat(
            base,
            TOKEN,
            "devstral:24b",
            [{"role": "user", "content": "hi"}],
            on_delta=pieces.append,
            timeout=10,
        )
    assert text == "hello"
    assert pieces == ["he", "llo"]


def test_non_streaming_returns_message():
    with running_server() as (base, _root):
        text = chat(
            base,
            TOKEN,
            "devstral:24b",
            [{"role": "user", "content": "hi"}],
            stream=False,
            timeout=10,
        )
    assert text == "ready"


def test_bad_token_surfaces_as_chat_error():
    with running_server() as (base, _root), pytest.raises(ChatError):
        chat(base, "wrong", "m", [{"role": "user", "content": "hi"}], timeout=10)


def test_unreachable_surfaces_as_chat_error():
    with pytest.raises(ChatError):
        chat("http://127.0.0.1:1/v1", TOKEN, "m", [], timeout=1)


def test_read_prompt_file_truncates(tmp_path):
    target = tmp_path / "big.py"
    target.write_text("x" * 100, encoding="utf-8")
    text = read_prompt_file(str(target), limit=10)
    assert text.startswith("x" * 10)
    assert "truncated" in text


def test_read_prompt_file_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_prompt_file(str(tmp_path / "nope.py"))
