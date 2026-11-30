# colab-agent

[English](README.md) · **繁體中文（香港）**

<p>
  <a href="https://colab.research.google.com/github/ManShingYip/colab-agent/blob/main/notebook/colab_ollama_server.ipynb"><img alt="Open in Colab" src="https://colab.research.google.com/assets/colab-badge.svg"></a>
  <a href="https://github.com/ManShingYip/colab-agent/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/ManShingYip/colab-agent/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%20%7C%203.13-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="不用 Docker" src="https://img.shields.io/badge/docker-none-brightgreen">
</p>

**把 Google Colab 的一張 GPU，變成一個有 token 保護、OpenAI 相容的端點 —— 而且明天網址變了也不用改設定。**

```
pipx install git+https://github.com/ManShingYip/colab-agent
```

> 未上 PyPI —— 由 git 裝係同一份 code。出咗 first release 之後就可以用
> `pipx install colab-agent`。

不用 Docker、不用資料庫，也沒有寫死的家目錄、帳號數目、port 或 model 名。

---

## 它解決甚麼

開 notebook 借 GPU 很容易，難的是之後每天：

| 會發生的事 | 代價 |
|---|---|
| tunnel **每次重開都換網址** | 每天手改編輯器設定 |
| `cloudflared --url …` 等於**無密碼公開 Ollama** | 掃到網址的人免費用你的 GPU |
| runtime 半夜斷線 | 編輯器只顯示 timeout，不會告訴你「tunnel 關了」 |
| 你有兩個 Google 帳號 | 兩份設定、兩套筆記，一次手快就送錯地方 |
| 想換 model | 重跑 notebook，或手改 JSON |

`colab-agent` 修的是**生命週期**，不是 model。三件小東西：

1. **跑在 Colab 裡面的代理**（`agent_proxy.py`）—— Bearer token、每個請求一行 JSON 日誌、`POST /v1/*` 原樣轉發（含 SSE）。Ollama 本身只綁 loopback。
2. **本機註冊表** —— 具名端點（`lab`、`spare`、`borrowed`…叫甚麼都可以），存在各平台正確的設定資料夾，token 另存 `0600` 檔案。
3. **會講出死因的探測** —— `UNREACHABLE` / `TOKEN_BAD` / `NOT_FOUND` / `MODEL_MISSING`，而不是一個 traceback。

```
你的編輯器 ──HTTPS + Bearer──► https://xxx.trycloudflare.com
                                    │  cloudflared / tailscale / ssh -L
                                    ▼
                            127.0.0.1:8000   agent_proxy.py   ← 認證 · 日誌 · 轉發
                                    ▼
                            127.0.0.1:11434  Ollama / llama.cpp
                                    └── Colab VM（GPU）
```

---

## 五分鐘上手

### 一、Colab 那邊

開 [`notebook/colab_ollama_server.ipynb`](notebook/colab_ollama_server.ipynb)，
**Runtime → Change runtime type → L4**，然後 **Run all**。

最後一個 cell 會印一行：

```
colab-agent add colab --url https://something.trycloudflare.com --token 3f9… --model devstral:24b
```

### 二、你電腦這邊

```bash
pipx install git+https://github.com/ManShingYip/colab-agent
```

把上面那行貼去終端，搞定。

```bash
colab-agent probe --update
```

```
 *  ID     STATE  DETAIL
    colab  OK     qwen3.8:27b, devstral:24b

usable: 1/1   (* = active)
```

### 三、明天

runtime 沒了、網址變了。開 notebook → **Run all** → 貼新的那一行。
編輯器設定完全不用動，因為它指向的是**名字** `colab`，不是網址。

---

## 常用指令

| 指令 | 作用 |
|---|---|
| `list` | 列出所有端點、網址、model、上次成功時間 |
| `add ID --url … --token …` | 新增（名字、數目都不限） |
| `set ID …` | 改網址 / token / model / context；`--clear-token` 清除 |
| `use ID` | 設為預設 |
| `rm ID` | 刪除（連 token 一併清） |
| `probe [ID…] --update` | 探測；`--update` 寫回結果 |
| `models [ID]` | 問主機實際有甚麼 model（`--json` 給腳本用） |
| `set-model ID devstral` | 換 model，不用重啟 Colab |
| `sync --format …` | 產生客戶端設定（見下） |
| `presets` | GPU → model 建議，加一個實查過的單檔 `hf.co` tag，附 `checked_at` 日期 |
| `doctor` | 顯示解析後的路徑、權限、token 狀態 |
| `ask "…" --file x.py` | 一次性提問，串流輸出，只用標準庫 |

---

## 接客戶端

```bash
colab-agent sync --format opencode   # provider 區塊 + secrets/colab.key
colab-agent sync --format cline      # Cline / Roo Code / Kilo 要填的值
colab-agent sync --format continue   # ~/.continue/config.yaml
colab-agent sync --format litellm    # config.yaml 片段
colab-agent sync --format env        # bash + PowerShell
colab-agent sync --format curl       # 不需要裝 Python 的測試指令
colab-agent sync --format json       # 自己寫腳本用
```

---

## 檔案放在哪

解析順序，沒有任何路徑寫死在程式裡：

1. `--home DIR`
2. `$COLAB_AGENT_HOME`
3. 平台預設

| 系統 | 資料夾 |
|---|---|
| Windows | `%APPDATA%\colab-agent` |
| macOS | `~/Library/Application Support/colab-agent` |
| Linux | `${XDG_CONFIG_HOME:-~/.config}/colab-agent` |

```
endpoints.json   名稱、網址、model、探測結果   （可以分享）
secrets.json     bearer token，POSIX 上 0600  （絕對不要分享）
```

**刻意不做** `~/.colab-agent` 的隱式 fallback —— 新裝的程式不應該沿用別人的註冊表。
真的要指向舊資料夾就設 `COLAB_AGENT_HOME`。

---

## 安全

**威脅：** `trycloudflare.com` 網址是公開且無認證的。掃證書透明度日誌的機器人一直在跑，
一個開放的 Ollama 端點幾分鐘內就會被找到。

**已做的：**

1. 沒有 `AGENT_TOKEN` 時 proxy **拒絕啟動**（`--insecure` 只供 loopback 測試）。
2. `hmac.compare_digest` 定時比較；失敗一律回同一個 `401`。
3. 每個請求一行 JSON 日誌；`grep '"auth_fail"'` 就看到掃描。
4. token 只存在 `secrets.json`，不在 `endpoints.json`。
5. model server 只綁 `127.0.0.1`，只有 proxy 對外。

**沒有做的（請自己注意）：**

- 流量會經過 Google 與 Cloudflare，**假設會被記錄**。不要送密碼、個人資料、機密。
- token 洩漏 = GPU 洩漏。重跑第一個 cell 就會換新 token。
- Colab 的服務條款仍然適用。這是給你**自己**用**自己**的 runtime，不是轉售算力的方法。

---

## 出錯時

先跑 `colab-agent probe`，它會把四種死法分開：

| 狀態 | 意思 | 解法 |
|---|---|---|
| `UNREACHABLE` | runtime 掛了 / tunnel 關了 | 重跑 notebook 最後兩個 cell |
| `TOKEN_BAD` | tunnel 通，token 過期 | 重跑第一個 cell，貼新 token |
| `NOT_FOUND` | port 錯，或網址沒有 `/v1` | 確認 tunnel 指向 `127.0.0.1:8000` |
| `MODEL_MISSING` | 主機正常，model 未 pull | `!ollama pull …` 再 `set-model` |
| `HTTP 502/503` | proxy 起了，Ollama 沒起 | 看 Colab 的 `/tmp/ollama.log` |

---

## 開發

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,proxy]"

pytest
ruff check . && ruff format --check .
python tools/build_notebook.py --check
```

Notebook 係由 `src/colab_agent/proxy.py` **自動生成**；committed 的 `.ipynb` 一過期，
測試就會 fail，所以 proxy 永遠不會變成兩份會漂移的源碼。

---

## 授權

MIT。見 [LICENSE](LICENSE)。

與 Google、Cloudflare、Ollama 無任何隸屬關係。
