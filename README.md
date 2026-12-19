<p align="center"><img src="assets/icon.png" width="96" alt=""></p>

# PartScout

A chat app that finds electronic components in Egyptian stores and compares their prices. Ask in English or Arabic ("how much is an ESP32?", "بكام HC-SR04؟"). A local AI model searches every store at once and gives you the cheapest in-stock options, with links to the product pages.

Everything runs on your own computer: the AI model, the search and the web page. No accounts and no API keys.

## Download and run (nothing to install)

**[→ Latest release](../../releases/latest)**

| Your computer | Download |
|---|---|
| Windows 10/11, 64-bit | `PartScout-Windows-x64.zip` |
| Mac with Apple Silicon (M1 or newer) | `PartScout-macOS-AppleSilicon.zip` |

1. Download the zip and **extract** it. Don't run it from inside the zip.
2. **Windows:** double-click **`PartScout.exe`**. If you see *"Windows protected your PC"*, click **More info → Run anyway**. The app isn't code-signed, so Windows shows this for any new download.
   **Mac:** right-click **`Start PartScout.command`** → **Open** → **Open**. If macOS only offers *Done*, go to **System Settings → Privacy & Security → Open Anyway**.
3. Your browser opens PartScout. **On first launch only**, it downloads the AI model (about 2.5 GB), showing a progress bar with the time left. You can already search stores while it downloads. If the download is interrupted, it picks up where it stopped next time.
4. Keep the PartScout window (black console / Terminal) open while you use it. Close it to quit.

**Needs:** 8 GB RAM recommended, ~4 GB free disk space, and internet (for the one-time download and for searching stores).

## What it does

1. **Understands the question.** The local model turns your message into store search terms (`ESP32`, `LM7805`, `HC-SR04`…), including follow-ups like "and the 38-pin one?".
2. **Searches every store at once.**
3. **Filters and sorts.** It drops loose matches (cases, shields, wrong part numbers) and puts in-stock items first, cheapest first.
4. **Writes a short comparison.** Every `[n]` in the text links to that product's page.

Prices and links always come from the stores. The model only plans and summarizes, so it can't invent a price or a link. If the model isn't ready yet, you still get the store results with a plain summary.

| Store | How it's searched |
|---|---|
| Makers Electronics | WooCommerce Store API (JSON) |
| Electra Store | product list (schema.org) inside its search page |
| Future Electronics | Shopify search JSON |
| RAM Electronics | Odoo shop search page |
| Spark Electronics | WooCommerce Store API (JSON) |
| Amazon.eg | search page (Amazon often blocks automated requests; then you get a link to Amazon's own search) |

Tips: `/search ESP32, NE555` skips the AI and searches directly. Each results card has links to every store's own results page.

## What's inside

| Part | Details |
|---|---|
| AI model | [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507), 4-bit GGUF (Apache-2.0), downloaded on first launch and checked with SHA-256 |
| AI engine | [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-server` (build b13400), shipped in the zip. It uses the Mac's GPU (Metal) and falls back to the CPU automatically |
| App | Python (FastAPI) + one plain-JavaScript page, packaged with PyInstaller |

## Run from source (any OS)

```bash
git clone https://github.com/abdelrahman-ezz46/partscout.git
cd partscout
./start.sh          # macOS / Linux
start.bat           # Windows
```

This makes a virtual environment, installs the requirements, then downloads the pinned llama.cpp engine for your OS and the model on first run. You need Python 3.10+.

### Use Ollama or another model server instead

In `config.json`, set `llm.provider` to `"ollama"` (with `base_url` `http://localhost:11434`), or to `"openai"` for any OpenAI-compatible server such as llama-server or LM Studio (`http://localhost:8080/v1`). You can then pick the model in the page.

### Use a different bundled model

Change `bundled.model` in `config.json` (`url`, `file`, `size`, `sha256`; leave `sha256` empty to skip the check). Any instruct model in GGUF format works with llama.cpp.

## Adding a store

If a shop runs on a supported platform, adding it takes one entry in `config.json` and no code:

```json
{ "name": "Some Shop", "type": "woocommerce", "base_url": "https://someshop.com", "enabled": true }
```

Types: `woocommerce`, `shopify`, `odoo`, `jsonld` (also needs `"search_url": "https://shop/search?q={q}"`), `amazon`.
To find a shop's platform: if `https://shop/wp-json/` answers, it's WooCommerce. If `https://shop/search/suggest.json?q=test` answers, it's Shopify. Product links like `/shop/product-name-123` mean Odoo.

## Troubleshooting

- **A store shows ✕.** Shops change their sites. Hover the ✕ for the error, or open `http://127.0.0.1:8000/api/search?q=esp32` to see what each store returns. The parsers are in `app/stores.py`, one small function per platform.
- **The model download keeps failing.** Download the file yourself from the `bundled.model.url` in `config.json` and put it in the `models` folder next to the app.
- **The AI engine won't start.** See `logs/llama-server.log`. The page also has a *Try again* button.
- **Port 8000 is busy.** PartScout picks another free port and prints the address in its window.

## How releases are built

Every push to `main`, and every release you publish on GitHub (**Releases → Draft a new release**), starts [`.github/workflows/release.yml`](.github/workflows/release.yml). It runs the tests, builds the Windows `.exe` and the Mac app with PyInstaller, and adds the pinned llama.cpp engine (plus the Microsoft C++ runtime DLLs it needs on Windows). Then it **runs each packaged app in self-test mode on a real Windows and Mac machine**: download the real model, start the engine, run real AI requests in English and Arabic, and load the web page. Only builds that pass get attached to the release. For a push to `main`, the zips are in the run's *Artifacts*.

To build one yourself: `pip install -r requirements.txt pyinstaller`, `pyinstaller partscout.spec`, `python tools/assemble.py --target windows-x64` (or `macos-arm64`).

## Project layout

```
launcher.py          entry point (PartScout.exe): starts engine + web app, --selftest
app/main.py          web server, streams events to the page
app/agent.py         plan → search → rank → answer
app/runtime.py       model download (resume + SHA-256) and llama-server supervision
app/stores.py        store adapters and parsers
app/ranking.py       relevance scoring
app/llm.py           client for llama-server / Ollama / OpenAI-compatible servers
static/index.html    the chat page (plain JS)
tools/assemble.py    turns a PyInstaller build into the release folder and zip
tests/               parser, ranking, runtime tests + fake services
```

Tests: `pip install pytest && python -m pytest`

## Credits

© 2026 Abdelrahman Ezz Eldin. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for llama.cpp, the model and the libraries. PartScout isn't affiliated with any of the stores.
