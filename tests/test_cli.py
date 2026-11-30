"""End-to-end CLI behaviour, with an isolated state directory every time."""

from __future__ import annotations

import json

from colab_agent.cli import main
from colab_agent.store import Registry
from stubs import TOKEN, running_server


def run(argv):
    return main(argv)


def test_add_list_use_rm(tmp_path, capsys):
    home = str(tmp_path / "state")
    assert run(["--home", home, "add", "lab", "--url", "lab.example.com", "--token", "t1"]) == 0
    assert (
        run(["--home", home, "add", "spare", "--url", "https://spare.example.com", "--token", "t2"])
        == 0
    )

    capsys.readouterr()
    assert run(["--home", home, "list"]) == 0
    output = capsys.readouterr().out
    assert "lab" in output and "spare" in output
    assert "https://lab.example.com/v1" in output

    assert run(["--home", home, "use", "spare"]) == 0
    assert Registry(tmp_path / "state").active() == "spare"

    assert run(["--home", home, "rm", "lab"]) == 0
    assert sorted(Registry(tmp_path / "state").ids()) == ["spare"]


def test_add_normalises_a_bare_host(tmp_path):
    home = str(tmp_path / "state")
    run(["--home", home, "add", "lab", "--url", "abc.trycloudflare.com"])
    endpoint = Registry(tmp_path / "state").require("lab")
    assert endpoint.base_url == "https://abc.trycloudflare.com/v1"


def test_set_never_writes_the_token_into_the_registry(tmp_path):
    home = str(tmp_path / "state")
    run(["--home", home, "add", "lab", "--url", "lab.example.com", "--token", "shh"])
    assert "shh" not in (tmp_path / "state" / "endpoints.json").read_text(encoding="utf-8")


def test_unknown_endpoint_is_an_error(tmp_path, capsys):
    home = str(tmp_path / "state")
    assert run(["--home", home, "use", "ghost"]) == 1
    assert "error:" in capsys.readouterr().err


def test_sync_json_output(tmp_path, capsys):
    home = str(tmp_path / "state")
    run(["--home", home, "add", "lab", "--url", "lab.example.com", "--token", "t"])
    capsys.readouterr()
    assert run(["--home", home, "sync", "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["base_url"] == "https://lab.example.com/v1"
    assert payload["token"] == "t"


def test_sync_writes_a_file(tmp_path, capsys):
    home = str(tmp_path / "state")
    run(["--home", home, "add", "lab", "--url", "lab.example.com", "--token", "t"])
    target = tmp_path / "out" / "provider.json"
    assert (
        run(
            [
                "--home",
                home,
                "sync",
                "--format",
                "opencode",
                "-o",
                str(target),
                "--opencode-dir",
                str(tmp_path / "oc"),
            ]
        )
        == 0
    )
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["provider"]["colab"]["options"]["apiKey"] == "{file:./secrets/colab.key}"
    assert (tmp_path / "oc" / "secrets" / "colab.key").read_text(encoding="utf-8").strip() == "t"


def test_probe_ok_and_update(tmp_path, capsys):
    home = str(tmp_path / "state")
    with running_server() as (base, _root):
        run(["--home", home, "add", "good", "--url", base, "--token", TOKEN])
        capsys.readouterr()
        assert run(["--home", home, "probe", "--update"]) == 0
        output = capsys.readouterr().out

    assert "OK" in output
    assert Registry(tmp_path / "state").get("good").last_ok


def test_probe_failure_exit_code(tmp_path, capsys):
    home = str(tmp_path / "state")
    run(["--home", home, "add", "dead", "--url", "http://127.0.0.1:1/v1", "--token", "t"])
    capsys.readouterr()
    assert run(["--home", home, "probe", "--timeout", "0.5"]) == 1
    assert "UNREACHABLE" in capsys.readouterr().out


def test_models_command(tmp_path, capsys):
    home = str(tmp_path / "state")
    with running_server() as (base, _root):
        run(["--home", home, "add", "good", "--url", base, "--token", TOKEN])
        capsys.readouterr()
        assert run(["--home", home, "models"]) == 0
    assert "devstral:24b" in capsys.readouterr().out


def test_set_model_rejects_a_missing_tag(tmp_path, capsys):
    home = str(tmp_path / "state")
    with running_server() as (base, _root):
        run(["--home", home, "add", "good", "--url", base, "--token", TOKEN])
        capsys.readouterr()
        assert run(["--home", home, "set-model", "good", "absent:1b"]) == 1
    assert "no 'absent:1b'" in capsys.readouterr().out


def test_set_model_accepts_a_unique_family(tmp_path, capsys):
    home = str(tmp_path / "state")
    with running_server() as (base, _root):
        run(["--home", home, "add", "good", "--url", base, "--token", TOKEN])
        assert run(["--home", home, "set-model", "good", "devstral"]) == 0
    assert Registry(tmp_path / "state").get("good").model == "devstral:24b"


def test_doctor_reports_paths(tmp_path, capsys):
    home = str(tmp_path / "state")
    assert run(["--home", home, "doctor"]) == 0
    output = capsys.readouterr().out
    assert "state dir" in output
    assert "colab-agent" in output


def test_presets_are_data_not_code(capsys):
    assert run(["presets"]) == 0
    output = capsys.readouterr().out
    assert "checked:" in output
    assert "presets.json" in output


def _presets():
    from importlib import resources

    text = resources.files("colab_agent").joinpath("presets.json").read_text(encoding="utf-8")
    return json.loads(text)


def test_presets_offers_a_pullable_single_file_tag(capsys):
    assert run(["presets"]) == 0
    output = capsys.readouterr().out
    assert "PULLABLE" in output
    assert "hf.co/" in output


def test_presets_pull_tags_are_single_file_and_fit_the_gpu():
    data = _presets()
    for item in data["gpus"]:
        pull = item["pull"]
        size = item["pull_size_gb"]
        vram = item["vram_gb"]
        # A sharded quant (...-00001-of-00004.gguf) cannot be pulled by tag.
        assert "-00001-of-" not in pull, pull
        assert pull.startswith("hf.co/"), pull
        assert 0 < size <= vram, (pull, size, vram)
    assert data["caveats"], "the traps that broke these tags must stay documented"
