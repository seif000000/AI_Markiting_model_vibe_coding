# Local LLM — Ollama, portable, inside the project

_Added 2026-08-18._ The AI brain now runs **on this machine, on the RTX 3070, with no API key
and no internet**. Everything — the binary and the model weights — lives inside the project
folder so the whole thing stays portable and never touches the full `C:` drive.

## Why

On 2026-08-17 the video pipeline produced **zero reels**. Both cloud providers were returning
403: the NVIDIA key ("Authorization failed") and the Gemini key
(`CONSUMER_SUSPENDED` — Google suspends keys that leak publicly). Reel planning is an LLM
step, so with no provider there is no plan, and with no plan there are no reels. Full write-up
in `docs/VIDEO_REELS_MONTAGE_FIX.md`.

A product that dies when one API key is revoked is not a product. Ollama removes that single
point of failure: **no key, no quota, no suspension, no network**. It also matches the
project's founding constraint — free and open-source first (`[[free-models-constraint]]`).

Gemini stays wired as the **cloud fallback** for when a bigger model is worth the call.

## Layout — everything on `D:`, inside the project

| What | Where | Size |
|---|---|---|
| Ollama binary + CUDA libs | `runtime/ollama/` | ~3.2 GB |
| Model weights | `backend/models/ollama/` | ~4.7 GB (`qwen2.5:7b`) |
| HuggingFace downloads (future) | `backend/models/hf/` | — |
| Whisper weights (existing) | `backend/models/whisper/` | ~2.9 GB |
| Vision weights (existing) | `backend/models/vision/` | — |

`runtime/` and `backend/models/*` are both git-ignored, so none of this is ever committed.

Pinned via **user environment variables** (persisted, so they survive a reboot):

```
OLLAMA_MODELS = d:\seif\New folder\AI_Markiting_model_vibe_coding\backend\models\ollama
HF_HOME       = d:\seif\New folder\AI_Markiting_model_vibe_coding\backend\models\hf
```

**This is a hard rule, not a preference** (founder's instruction, 2026-08-18): any AI model or
anything project-related is downloaded **into the project folder**. `C:` has **0 bytes free**
of 166 GB — see Fault 4 in `docs/VIDEO_REELS_MONTAGE_FIX.md`. Installers that default to
`C:\Users\...\AppData\Local\Programs` will fail, which is why the **portable zip** is used
instead of `OllamaSetup.exe`.

## Install (what was actually done, and how to redo it)

The **portable zip**, not the installer — it extracts anywhere and never writes to `C:`.

```bash
# 1) download (see "Downloading big files" below — a single stream is 40x slower)
curl -sIL https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip

# 2) extract into the project
Expand-Archive runtime/ollama/ollama.zip -DestinationPath runtime/ollama -Force

# 3) run the server with models pinned inside the project
OLLAMA_MODELS="<project>/backend/models/ollama" ./runtime/ollama/ollama.exe serve

# 4) pull the model
./runtime/ollama/ollama.exe pull qwen2.5:7b
```

Verified on start-up — the GPU is picked up automatically:

```
inference compute id=0 library=CUDA compute=8.6 name=CUDA0
  description="NVIDIA GeForce RTX 3070" driver=12.6 type=discrete
  total="8.0 GiB" available="6.9 GiB"
vram-based default context: default_num_ctx=4096
```

`qwen2.5:7b` at ~4.7 GB fits in 6.9 GiB of free VRAM, so planning runs fully on the GPU.
Note this is **Ollama's own CUDA build** — it does not depend on the project's `torch`, which
is still the CPU-only wheel (`[[hardware-gpu]]`).

## Wiring it into the app

The gateway already supports Ollama — `app/providers/llm/gateway.py` registers
`OllamaProvider` and picks the primary from settings, falling back when
`is_available()` fails. So this is config only, no code:

```ini
# backend/.env
DEFAULT_LLM_PROVIDER=ollama
LLM_FALLBACK_PROVIDER=gemini
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5:7b
```

> Only flip `DEFAULT_LLM_PROVIDER` **after** `ollama serve` is confirmed up and the model is
> pulled. Pointing the primary at a dead Ollama just adds a timeout in front of an already
> dead Gemini.

The server must be running for the app to use it. Start it alongside the backend (a
`START-SERVER.bat` step is the obvious follow-up).

## Downloading big files — the 40x lesson

GitHub throttles **each connection** to ~170 KB/s. It does not throttle the link. Measured on
this machine, same file, same minute:

| Method | Throughput | 1.4 GB download |
|---|---|---|
| `curl` single stream | 171 KB/s | ~2.4 hours |
| `winget` | stalled at 0 B | never finished |
| **8 parallel ranged connections** | **6.6 – 8.7 MB/s** | **~3 minutes** |

`runtime/ollama/pget.sh` implements it: split by `Content-Length` into N byte ranges, one
`curl -r` per range in parallel, then `cat` the parts in order and assert the assembled size
matches exactly. Use it for any large model or runtime download.

Two traps worth remembering:

- **`curl -C -` and `-r` cannot be combined** — curl exits with "option -r: is badly used here".
  Ranged chunks handle their own retries via `--retry`; drop the resume flag.
- **A stalled download is not always the network.** `winget` sitting at 0 bytes and pip's
  `IncompleteRead` were both **out-of-disk**, not connectivity. Check `df -h` before blaming
  the connection — a 5 MB throughput probe proved the link was fine while everything failed.

## Status

- [x] Ollama 0.32.14 portable, extracted to `runtime/ollama/`
- [x] Server running, RTX 3070 detected via CUDA
- [x] Model storage pinned to `backend/models/ollama/`, HF pinned to `backend/models/hf/`
- [x] `qwen2.5:7b` pulled (4.68 GB) and answering — **66 tok/s**, ~3 s for a short Arabic reply
- [x] `DEFAULT_LLM_PROVIDER=ollama` live; gateway health `{nvidia, gemini, ollama}` all reachable,
      prompts served by `ollama / qwen2.5:7b` (previous `.env` saved as `.env.bak-2026-08-18`)
- [x] **Proven end-to-end** — the source that produced zero reels on 2026-08-17 now plans 2
      reels and renders a finished MP4 with SFX in the audio. See `docs/VIDEO_REELS_MONTAGE_FIX.md`.
- [ ] New Gemini key for the cloud fallback (founder) — no longer blocking
- [ ] Auto-start Ollama from `START-SERVER.bat`

## Model choice — measured, not assumed

Two models were pulled and run on the **same prompts** before choosing. `qwen2.5:7b` was the
first pick and lost on both axes:

| | `qwen2.5:7b` | **`aya-expanse:8b`** (in use) |
|---|---|---|
| Egyptian hook | **broke — code-switched into Chinese mid-sentence** | clean Egyptian: `عملتلكم فري سيشن تتعرف فيها على الكورس` |
| Egyptian caption | passable | natural: `الكورس بيبدأ الأسبوع الجاي، استعدوا يا جماعة!` |
| Reel planning (structured JSON) | 2 plans | **3 plans, 19 s** |
| Size | 4.68 GB | 5.06 GB |

Aya is Cohere's multilingual model with real Arabic training, which is why it holds Egyptian
colloquial where a general-purpose model collapses. `OLLAMA_MODEL=aya-expanse:8b`. Both stay
on disk, so switching back is one env var.

Still not perfect: Aya sometimes appends an MSA explanation of its own answer
(`في هذه الجملة، نؤكد على أن...`). Strip or re-prompt if that reaches the user. The founder's
rule is 100% Egyptian colloquial, never formal MSA (`[[egyptian-voice-preference]]`).

## Encoding trap

Send prompts as **UTF-8 encoded JSON**. Piping Arabic through a Git-Bash `curl -d` argument
mangles it — the model received garbage and replied in Chinese asking for clarification. The
same prompt sent via `json.dumps(...).encode('utf-8')` answered correctly in Egyptian Arabic.
The app is unaffected (httpx encodes properly); this only bites manual shell testing.
