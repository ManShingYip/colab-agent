"""The notebook must be generated, never hand-edited."""

from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_builder():
    spec = importlib.util.spec_from_file_location(
        "build_notebook", ROOT / "tools" / "build_notebook.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_committed_notebook_matches_source():
    builder = load_builder()
    expected = builder.dumps(builder.build())
    actual = (ROOT / "notebook" / "colab_ollama_server.ipynb").read_text(encoding="utf-8")
    assert actual == expected, "run `python tools/build_notebook.py`"


def test_notebook_embeds_the_real_proxy_verbatim():
    builder = load_builder()
    notebook = builder.build()
    proxy_source = (ROOT / "src" / "colab_agent" / "proxy.py").read_text(encoding="utf-8")
    writefile_cells = [
        "".join(cell["source"])
        for cell in notebook["cells"]
        if cell["cell_type"] == "code" and "".join(cell["source"]).startswith("%%writefile")
    ]
    assert len(writefile_cells) == 1
    assert writefile_cells[0].endswith(proxy_source)


def test_notebook_has_no_absolute_user_paths():
    builder = load_builder()
    text = builder.dumps(builder.build())
    for needle in ("C:\\Users", "/Users/", "/home/", "acc1", "acc2", "acc3"):
        assert needle not in text, f"hard-coded {needle!r} leaked into the notebook"


def test_every_code_cell_compiles():
    builder = load_builder()
    for index, cell in enumerate(builder.build()["cells"]):
        if cell["cell_type"] != "code":
            continue
        source = "".join(cell["source"])
        if source.startswith("%"):
            source = source.partition("\n")[2]
        compile(source, f"cell{index}", "exec")
