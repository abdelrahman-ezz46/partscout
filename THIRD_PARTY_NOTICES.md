# Third-party software and models

PartScout's own code is © 2026 Abdelrahman Ezz Eldin. It ships or downloads:

| Component | Use | License |
|---|---|---|
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (build b13400, `llama-server`) | Runs the AI model locally. Included in the release zips under `runtime/llama`. | MIT |
| [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507), GGUF Q4_K_M by [Unsloth](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | The AI model. Downloaded from Hugging Face on first launch (not stored in this repo). | Apache-2.0 |
| Microsoft Visual C++ runtime DLLs (Windows build only) | Needed by `llama-server.exe`. | Microsoft Visual C++ Redistributable terms |
| Python, FastAPI, Starlette, Uvicorn, Pydantic, HTTPX, Beautiful Soup | The app itself, bundled by PyInstaller. | PSF, MIT, BSD-3, BSD-3, MIT, BSD-3, MIT |
| PyInstaller bootloader | Starts the packaged app. | GPL-2.0 with the bootloader exception |

Store names (Makers Electronics, Electra Store, Future Electronics, RAM Electronics,
Spark Electronics, Amazon.eg) belong to their owners. PartScout isn't affiliated with
any of them; it reads their public search pages the way a browser does, one search
at a time, and caches results for 10 minutes.
