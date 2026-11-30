"""Generate ``notebook/colab_ollama_server.ipynb`` from the real source files.

The proxy is the security boundary of this project, so it must not exist in two
diverging copies. The notebook embeds ``src/colab_agent/proxy.py`` verbatim at
build time; ``tests/test_notebook_sync.py`` re-runs this script and fails CI if
the committed notebook is stale.

    python tools/build_notebook.py          # write the notebook
    python tools/build_notebook.py --check  # exit 1 if it is out of date
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PROXY_SOURCE = ROOT / "src" / "colab_agent" / "proxy.py"
PRESETS = ROOT / "src" / "colab_agent" / "presets.json"
TARGET = ROOT / "notebook" / "colab_ollama_server.ipynb"

INTRO = """# colab-agent — Colab GPU → OpenAI-compatible endpoint

Turns one Colab runtime into a **token-protected** OpenAI-compatible URL that
Cline, Roo Code, Continue, opencode, LiteLLM, or plain `curl` can talk to.

### Run it

1. **Runtime → Change runtime type → L4** (or whatever GPU you have)
2. **Run all**
3. The last cell prints one `colab-agent …` command — copy it to your machine
4. When you are done: **Runtime → Disconnect and delete runtime** — an idle
   runtime keeps spending your quota

### Am I actually on Colab?

| Kernel name shown top-right | Meaning |
|---|---|
| `Python 3 (ipykernel) … (Colab)` | ✅ cloud GPU |
| `Python 3.12…` with no `(Colab)` | ❌ local machine, no GPU |

The first cell also prints `核心：Colab 雲端` or `本機`.

> Nothing here is specific to one OS, one home directory, or one model tag.
> Edit the config block below; the rest adapts.
"""

CONFIG = '''# ==================== 設定（只需改這裡）====================
# MODEL_ID = ""   → 用這個 runtime 上第一個已 pull 的模型
# MODEL_ID = "x"  → 指定 tag；pull 不到就會停下來報錯，不會靜靜換成別的
MODEL_ID = ""
CONTEXT_LENGTH = 16384      # L4 24GB：16384 夠用；A100 / G4 可試 32768
NUM_PARALLEL = 1
AGENT_TOKEN = ""            # "" → 每次 runtime 自動產生一個新的
ENDPOINT_ID = "colab"       # 你本機 endpoints.json 用的名字，隨便改
# ==========================================================

import importlib.util
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request

ON_COLAB = os.path.exists("/content")


def tmp(*parts):
    """Colab uses /tmp; Windows uses %TEMP%."""
    base = "/tmp" if os.name != "nt" else (os.environ.get("TEMP") or ".")
    path = pathlib.Path(base).joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


PIDFILE = tmp("agent_proxy.pid")


def stop_old_proxy():
    """Re-running a cell must not leave two proxies fighting for port 8000."""
    pid = None
    try:
        pid = int(pathlib.Path(PIDFILE).read_text().strip())
    except (OSError, ValueError):
        pass
    if pid:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        else:
            try:
                os.kill(pid, 15)
            except OSError:
                pass
    elif os.name != "nt":
        subprocess.run(["pkill", "-f", "agent_proxy.py"], capture_output=True)
    pathlib.Path(PIDFILE).unlink(missing_ok=True)
    time.sleep(1)


def ensure_proxy_deps():
    """fastapi / uvicorn / httpx are present on most Colab images, but not all."""
    missing = [
        name for name in ("fastapi", "uvicorn", "httpx")
        if importlib.util.find_spec(name) is None
    ]
    if missing:
        print("⏳ pip install", ", ".join(missing))
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *missing], check=False)


def ensure_ollama():
    """Return the ollama binary path, installing it on Colab when missing."""
    found = shutil.which("ollama")
    if found:
        return found
    if not ON_COLAB:
        raise RuntimeError("Ollama is not installed: https://ollama.com/download")

    print("⏳ 安裝 Ollama（約 1 分鐘）…")
    subprocess.run(
        "apt-get update -qq && apt-get install -y -qq zstd",
        shell=True, check=False, capture_output=True,
    )
    subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=False)

    found = shutil.which("ollama") or (
        "/usr/local/bin/ollama" if os.path.exists("/usr/local/bin/ollama") else None
    )
    if not found:
        raise RuntimeError(
            "Ollama install failed (usually a missing zstd). Run manually:\\n"
            "  !apt-get update -qq && apt-get install -y -qq zstd "
            "&& curl -fsSL https://ollama.com/install.sh | sh"
        )
    return found


def running_version(timeout=2):
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=timeout) as r:
            return json.loads(r.read()).get("version")
    except Exception:  # noqa: BLE001
        return None


def wait_ollama(timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        version = running_version()
        if version:
            return version
        time.sleep(1)
    raise RuntimeError("Ollama did not start; see " + tmp("ollama.log"))


def installed_models():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=10) as r:
            return [item.get("name", "") for item in json.loads(r.read()).get("models", [])]
    except Exception:  # noqa: BLE001
        return []


def gpu_summary():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=20,
        ).stdout.strip()
        return out.splitlines()[0] if out else ""
    except Exception:  # noqa: BLE001
        return ""


def vram_gb(summary):
    match = re.search(r"(\\d+)\\s*(MiB|GiB|MB|GB)", summary or "")
    if not match:
        return 0
    value = int(match.group(1))
    return round(value / 1024) if match.group(2).upper().startswith("MI") else value


def suggest_models(summary):
    vram = vram_gb(summary)
    rows = [item for item in PRESETS.get("gpus", []) if vram and item["vram_gb"] <= vram]
    return (rows or PRESETS.get("gpus", []))[-1:] or PRESETS.get("gpus", [])


if not AGENT_TOKEN:
    AGENT_TOKEN = secrets.token_urlsafe(24)
os.environ["AGENT_TOKEN"] = AGENT_TOKEN

ensure_proxy_deps()
OLLAMA_BIN = ensure_ollama()

print("核心：", "Colab 雲端" if ON_COLAB else "本機（冇用到 Colab 算力）")
gpu = gpu_summary()
if gpu:
    print("GPU：", gpu)

env = os.environ.copy()
env.update({
    "OLLAMA_HOST": "0.0.0.0:11434",
    "OLLAMA_ORIGINS": "*",
    "OLLAMA_KEEP_ALIVE": "-1",          # keep the model resident in VRAM
    "OLLAMA_CONTEXT_LENGTH": str(CONTEXT_LENGTH),
    "OLLAMA_NUM_PARALLEL": str(NUM_PARALLEL),
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
})

existing = running_version(timeout=5)
if existing and os.name == "nt":
    print(f"✅ 沿用本機 Ollama v{existing}")
else:
    if os.name != "nt":
        subprocess.run(["pkill", "-f", "ollama serve"], capture_output=True)
        time.sleep(1)
    log = open(tmp("ollama.log"), "w")
    subprocess.Popen([OLLAMA_BIN, "serve"], env=env, stdout=log, stderr=subprocess.STDOUT)
    print(f"✅ Ollama v{wait_ollama()} 就緒")

# ---- GPU → model 建議表：純資料，來自 presets.json，可以自己改 ----
PRESETS = json.loads(r"""__PRESETS__""")

available = installed_models()
if MODEL_ID and MODEL_ID not in available:
    print(f"MODEL_ID = {MODEL_ID!r} 尚未 pull，下一個 cell 會下載。")
elif not MODEL_ID:
    if available:
        MODEL_ID = available[0]
        print(f"MODEL_ID 留空 → 用 VM 上第一個模型：{MODEL_ID}")
    else:
        picks = suggest_models(gpu)
        print("❌ 這個 runtime 上一個模型都未有，而 MODEL_ID 又留空。\\n")
        if picks:
            print("依你的 GPU 建議（資料來自 presets.json，可自行改）：\\n")
            for item in picks:
                print(f"  MODEL_ID = {item['model']!r}   "
                      f"{item['size_gb']}GB / {item['context']}  — {item['note']}")
                if item.get("pull"):
                    print(f"    或直接 pull 單檔：{item['pull']}  （{item['pull_size_gb']}GB）")
            for caveat in PRESETS.get("caveats", []):
                print(f"  ! {caveat}")
        else:
            print("去 https://ollama.com/library 揀一個放得入 VRAM 的 tag。")
        raise RuntimeError("把上面的 MODEL_ID 填入設定格，然後 Run All。")

print(f"✅ context = {CONTEXT_LENGTH}，model = {MODEL_ID}")
'''

PULL = """# ==== 下載模型（第一次 3–5 分鐘；已有就秒過）====
import subprocess

if not ON_COLAB:
    print("⚠️  本機執行：模型要放得入你張 GPU")

subprocess.run([OLLAMA_BIN, "pull", MODEL_ID], check=True)
print("✅", MODEL_ID, "已下載")
"""

START_PROXY = """# ==== 啟動安全代理 + warm-up ====
import json, os, pathlib, subprocess, sys, time, urllib.error, urllib.request

if "AGENT_TOKEN" not in globals() or "MODEL_ID" not in globals():
    raise RuntimeError("請由上一個 cell 開始順序執行")

stop_old_proxy()

env = os.environ.copy()
env["AGENT_TOKEN"] = AGENT_TOKEN
env["PROXY_TIMEOUT"] = "900"
env["PROXY_LOG"] = tmp("colab-agent-access.log")
proxy_log = open(tmp("proxy.log"), "w")
proc = subprocess.Popen(
    [sys.executable, "agent_proxy.py"], env=env, stdout=proxy_log, stderr=subprocess.STDOUT,
)
pathlib.Path(PIDFILE).write_text(str(proc.pid))


def local_health():
    request = urllib.request.Request(
        "http://127.0.0.1:8000/health",
        headers={"Authorization": f"Bearer {AGENT_TOKEN}"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())


health = None
for _ in range(30):
    if proc.poll() is not None:
        print(open(tmp("proxy.log")).read()[-800:])
        raise RuntimeError("proxy 起唔到：8000 可能被另一個進程佔用")
    try:
        health = local_health()
        break
    except Exception:  # noqa: BLE001
        time.sleep(1)
if health is None:
    print(open(tmp("proxy.log")).read()[-800:])
    raise RuntimeError("proxy 起唔到，見上面的訊息")

print("✅ proxy 就緒（127.0.0.1:8000，Bearer token 已啟用）")

payload = json.dumps({
    "model": MODEL_ID,
    "messages": [{"role": "user", "content": "reply with one word: ready"}],
    "stream": False,
    "max_tokens": 16,
}).encode()
request = urllib.request.Request(
    "http://127.0.0.1:8000/v1/chat/completions",
    data=payload,
    headers={"content-type": "application/json", "authorization": f"Bearer {AGENT_TOKEN}"},
)
started = time.time()
try:
    with urllib.request.urlopen(request, timeout=900) as response:
        json.loads(response.read())
    print(f"✅ {MODEL_ID} 已入 VRAM（{time.time() - started:.1f}s）")
except urllib.error.HTTPError as exc:
    print(f"⚠️  warm-up 失敗：HTTP {exc.code} — {exc.read()[:200]!r}")
    print("   第一個真正請求會慢一點，但通常仍然可用。")
"""

TRANSPORT = """# ==== 選擇連線方式 → 印出設定指令 ====
# 只改這一行就可以換模式，毋須重跑上面任何 cell，模型亦不會被卸載。
MODE = "tunnel"          # "tunnel" | "tailscale" | "vscode"

import json, os, re, subprocess, time

proxy_url = "http://127.0.0.1:8000"

if MODE == "vscode":
    public_url = proxy_url
    print("模式：vscode — 需要 VS Code 的 Ports 分頁轉發 8000（本機 → 遠端）")

elif MODE == "tailscale":
    try:
        from google.colab import userdata
        ts_key = userdata.get("TS_AUTHKEY")
    except Exception as exc:
        raise RuntimeError("請先在 Colab Secrets 建立 TS_AUTHKEY") from exc

    if not os.path.exists("/usr/bin/tailscale"):
        print("⏳ 安裝 tailscale…")
        subprocess.run("curl -fsSL https://tailscale.com/install.sh | sh", shell=True, check=False)

    subprocess.run(["pkill", "-f", "tailscaled"], capture_output=True)
    time.sleep(1)

    tun_ok = os.path.exists("/dev/net/tun")
    ts_log = open("/tmp/tailscaled.log", "w")
    args = ["tailscaled"] if tun_ok else [
        "tailscaled", "--tun=userspace-networking", "--socks5-server=127.0.0.1:1055",
    ]
    subprocess.Popen(args, stdout=ts_log, stderr=subprocess.STDOUT)
    time.sleep(5)

    subprocess.run(
        ["tailscale", "up", "--authkey", ts_key,
         "--hostname", "colab-agent", "--accept-routes=false"],
        check=False,
    )
    time.sleep(3)

    ip = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True)
    ip = (ip.stdout.strip().splitlines() or [""])[0]

    if tun_ok and ip:
        public_url = f"http://{ip}:8000"
    else:
        subprocess.run(["tailscale", "serve", "--bg", "8000"], check=False)
        status = json.loads(subprocess.run(
            ["tailscale", "status", "--json"], capture_output=True, text=True
        ).stdout or "{}")
        dns_name = (status.get("Self") or {}).get("DNSName", "").rstrip(".")
        if not dns_name:
            raise RuntimeError("tailscale 未連上，見 /tmp/tailscaled.log")
        public_url = f"https://{dns_name}"
    print("模式：tailscale →", public_url)

else:  # tunnel
    CF = "/usr/local/bin/cloudflared"
    if not os.path.exists(CF):
        print("⏳ 下載 cloudflared（約 40MB，第一次要等）…")
        subprocess.run(
            "wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/"
            "cloudflared-linux-amd64 -O /usr/local/bin/cloudflared && "
            "chmod +x /usr/local/bin/cloudflared",
            shell=True, check=False,
        )

    subprocess.run(["pkill", "-f", "cloudflared"], capture_output=True)
    time.sleep(1)

    cf_log = open("/tmp/cloudflared.log", "w")
    subprocess.Popen(
        [CF, "tunnel", "--url", proxy_url, "--no-autoupdate"],
        stdout=cf_log, stderr=subprocess.STDOUT,
    )

    public_url = None
    for _ in range(45):
        time.sleep(2)
        with open("/tmp/cloudflared.log") as handle:
            match = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", handle.read())
        if match:
            public_url = match.group(0)
            break
    if not public_url:
        raise RuntimeError("拿不到 tunnel 網址，見 /tmp/cloudflared.log")
    print("模式：tunnel →", public_url)

print()
print("=" * 72)
print("在你的電腦上執行（任何資料夾都可以）：")
print()
print(f"  colab-agent add {ENDPOINT_ID} --url {public_url} --token {AGENT_TOKEN} --model {MODEL_ID}")
print()
print("未有 CLI？")
print("  pipx install git+https://github.com/ManShingYip/colab-agent")
print()
print("之後每次重開 runtime，網址都會變，再貼一次上面那行即可。")
print("檢查：colab-agent probe --update    切換：colab-agent use <id>")
print("=" * 72)
"""

OUTRO = """## 之後每天怎麼用

1. 開這個 notebook → **Runtime → Change runtime type → L4**
2. **Run all**
3. 最後一個 cell 印出的一行 → 貼去你電腦的終端
4. `colab-agent probe --update` 確認真的通

**收工：** Runtime → **Disconnect and delete runtime**。
閒置的 runtime 一樣會扣你的 Colab 額度。

### 網址每天都在變，這是正常的

trycloudflare 每次啟動都給一個新網址。你不需要改編輯器設定 ——
`colab-agent` 把「名字」同「網址」分開存，改名只需要 `colab-agent set`。

### 出錯時

| 症狀 | 解法 |
|---|---|
| 安裝 Ollama 報 `zstd` | 重跑第一個 cell（已內建自動補裝） |
| kernel 名冇 `(Colab)` | 你跑緊本機，重選 kernel |
| `UNREACHABLE` | runtime 斷線或 tunnel 關了；重跑最後兩個 cell |
| `TOKEN_BAD` | token 過期；重跑第一個 cell 再貼新的 |
| `NOT_FOUND` | 網址沒有 `/v1`，或者 tunnel 指錯 port |
| `MODEL_MISSING` | `!ollama pull <model>`，然後 `colab-agent set-model …` |
| 第一個 request 等很久 | 模型首次載入 VRAM，正常 |
| `CUDA out of memory` | 換細模型，或降 `CONTEXT_LENGTH` / `NUM_PARALLEL` |

### 安全

- 沒有 token 的請求一律 401；`agent_proxy.py` 沒 token 時拒絕啟動。
- 存取日誌：`!tail -n 20 /tmp/colab-agent-access.log`
- 經 Google / Cloudflare 的內容會被記錄：**不要送密碼、個人資料、機密**。
"""


def _source(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _markdown(text: str) -> dict[str, Any]:
    return {"cell_type": "markdown", "metadata": {}, "source": _source(text)}


def _code(text: str) -> dict[str, Any]:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": _source(text),
    }


def build() -> dict[str, Any]:
    proxy = PROXY_SOURCE.read_text(encoding="utf-8")
    presets = json.loads(PRESETS.read_text(encoding="utf-8"))
    presets_block = json.dumps(presets, indent=2, ensure_ascii=False)
    if '"""' in presets_block:
        raise SystemExit("presets.json must not contain triple quotes")

    config = CONFIG.replace("__PRESETS__", presets_block)

    cells = [
        _markdown(INTRO),
        _code(config),
        _code("%%writefile agent_proxy.py\n" + proxy),
        _code(PULL),
        _code(START_PROXY),
        _code(TRANSPORT),
        _markdown(OUTRO),
    ]

    return {
        "cells": cells,
        "metadata": {
            "colab": {"provenance": [], "toc_visible": True},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def dumps(notebook: dict[str, Any]) -> str:
    return json.dumps(notebook, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Colab notebook from source")
    parser.add_argument("--check", action="store_true", help="fail if the notebook is stale")
    args = parser.parse_args(argv)

    rendered = dumps(build())
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != rendered:
            print(f"{TARGET} is out of date — run: python tools/build_notebook.py", file=sys.stderr)
            return 1
        print(f"{TARGET} is up to date")
        return 0

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with open(TARGET, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(rendered)
    print(f"wrote {TARGET} ({len(rendered)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
