# Reels shipped silent — root-cause investigation & fix

_2026-08-18. Branch `feat/video-understanding-reels`._

**Symptom reported:** "مش شغاله خالص و مش بروفيشنال و مفيش اي ساوند ايفيكت" — you upload a
video, get one output instead of a montage + reels, and whatever does come out has no sound
effects and looks flat.

This was **five independent faults stacked on top of each other**, which is why it read as
"nothing works". They are documented separately below because each has its own fix and its
own owner. Faults 1–4 were found by investigating the logs; **fault 5 only surfaced once the
first two were fixed and a real reel could finally be rendered** — the unit tests mock ffmpeg,
so nothing but an end-to-end run could have caught it.

Investigated with the `superpowers:systematic-debugging` skill: evidence first, no fix
proposed before the root cause was located in the logs and the code.

---

## Fault 1 — Both LLM providers were dead (why you got ZERO reels)

### Evidence

`logs/backend.out.log` for source `ae6267b8-d5f8-4029-ad72-8f8eeaaec17a` (2026-08-17 18:31):

```
18:31:37 | httpx   | POST https://integrate.api.nvidia.com/v1/chat/completions "403 Forbidden"
18:31:37 | WARNING | Primary provider 'nvidia' failed (NVIDIA API error 403: Authorization failed);
                     falling back to 'gemini'.
18:31:38 | httpx   | POST .../gemini-flash-latest:generateContent "403 Forbidden"
18:31:38 | INFO    | understanding: story layer failed (Gemini API error 403:
                     "Permission denied: Consumer 'api_key:AIza...' has been suspended."
                     "reason": "CONSUMER_SUSPENDED")
18:31:38 | INFO    | source ae6267b8...: 1 output(s) planned (0 reel plan(s) proposed, 0 compiled)
```

Confirmed in the database — that source produced exactly one `video_jobs` row, `kind="full"`.

### Root cause

The **Gemini key was suspended by Google**, and the NVIDIA key returns 403 as well. Reel
planning is an LLM step (`reels.plan_reels`), so with no working provider the pipeline
proposes zero reels and only the deterministic full montage survives. Nothing is broken in
the reel code — it is simply never reached.

`CONSUMER_SUSPENDED` is what Google returns for a key that leaked publicly. This is the key
`PROGRESS.md` §7 has had on the "rotate before pushing" list — the rotation never happened,
and the key was suspended in the meantime.

### Fix

Two independent paths, so a dead key can never take the product down again:

1. **Local, permanent:** Ollama running on this machine — see `docs/LOCAL_LLM_OLLAMA.md`.
   No key, no quota, no suspension, works offline.
2. **Cloud fallback:** a new Gemini key from https://aistudio.google.com/apikey, in
   `backend/.env` only (git-ignored). **Still outstanding — needs the founder.**

---

## Fault 2 — Reels were compiled with SFX hardcoded to empty (the real code bug)

### Evidence

`backend/app/modules/video/plan_compiler.py`, `compile_plan()` — before the fix:

```python
graphics=_chips(plan.get("chip_words"), rw), sfx=[],
music={"mood": plan.get("music_mood", "neutral"), "gain_db": -20.0, "enabled": True},
broll=[], video=video)
```

`sfx=[]` was **written into the code**, not derived from anything. Every reel therefore
compiled to: the cut + captions + a few yellow keyword chips. Nothing else.

Meanwhile the **full montage** went through a completely different builder,
`VideoService._build_full_timeline` → `_plan_full_montage` (`service.py:747`), which runs the
whole rule-based engine: `analysis.classify` → `planner.plan_montage` → `semantics.match_cues`
→ `vision.detect_highlights`, producing SFX, keyword pops, semantic emoji stickers,
emotion-matched emoji, motion FX (progress bar / glitch / shake / blur-on-cut) and a music bed.

So the two outputs from the same upload had wildly different production value, by
construction. The reel — the thing meant to be the punchiest deliverable — got the least.

### Why it happened

`compile_plan` was built for the **AI Director** flow (Task 4/6, `docs/VIDEO_AI_DIRECTOR.md`),
where a human approves a plan and can then hand-edit everything on the timeline. In that
context an empty SFX track is a defensible starting point. When Task 10 reused the same
compiler to mass-produce reels **with no human in the loop**, that empty track became the
final output and nobody re-checked the assumption.

### Fix

`compile_plan` now takes an **optional** `montage` cue set and merges it:

```python
def compile_plan(plan, content_map, source_video, words, base, out_dir,
                 montage: Optional[Dict] = None) -> Dict:
```

- `montage` given → the reel gets SFX, stickers, emotion emoji, motion FX and the music bed.
- `montage` omitted → byte-identical behaviour to before, so the **AI Director approve-plan
  path is untouched** (locked down by its own test).

Merge rules, all deliberate:

| Element | Rule | Why |
|---|---|---|
| `graphics` | plan chips **+** montage stickers | additive — a reel never loses the Director's chosen chips |
| `sfx` | from montage | the whole point of the fix |
| `effects` | union of base + montage | neither layer silently drops the other's effects |
| `caption_style` | **plan wins**, montage is fallback | the Director picked it for this specific reel |
| `music_mood` | **plan wins**, montage is fallback | same reason |
| `fx` | from montage | motion beats are computed from the cut |

Caller (`service.py`, the reel loop):

```python
ordered = plan_compiler.ordered_segments(plan, content_map)
reel_montage = VideoService._plan_full_montage(understanding, ordered) if ordered else None
compiled = plan_compiler.compile_plan(..., montage=reel_montage)
```

The engine is reused rather than reimplemented. `_plan_full_montage` already takes the cut's
clip list and remaps every cue onto output time, and `ordered_segments()` returns clips with
the **same** `src_start` / `src_end` / `out_start` keys `_offset_clips` produces — so the
existing remap works on a reel unchanged. A cue that lands in a dropped segment is dropped,
exactly like a caption word.

The whole call stays inside the existing per-reel `try/except`, so a montage failure still
costs only that one reel, never the full montage or the other reels.

### Verification

- New test `backend/tests/video/test_plan_compiler_montage.py` — SFX reach the timeline,
  stickers ride alongside chips, motion FX land on `base`, and the plan's art direction
  outranks the engine's. Plus a guard test that the no-montage (Director) path is unchanged.
- New test in `test_source_service.py` — drives the **real** `run_source` pipeline and asserts
  the produced reel's SFX track is non-empty and every cue falls inside the reel's own
  (shorter) duration.
- **The new test was confirmed to FAIL without the fix** (temporarily forced `montage=None`,
  watched it go red, restored) — it is a real regression guard, not a test that passes anyway.
- **Full suite: 109 passed.**
- Traced the chain to the end so this is not just data in a JSON blob: `timeline` sfx track →
  `sfx_lib.resolve()` → `os.path.exists` → `composer.mix_sfx` (`service.py:1605-1614`). Checked
  live that `pop.wav` / `whoosh.wav` / `bell.wav` / `ding.wav` all resolve to real files.

### Measured effect

A 30-second reel cut from a 90-second source, same engine, same input:

| Output | SFX | Graphics | Cue density |
|---|---|---|---|
| Full montage (90s) | 24 | 15 | 0.43 cues/sec |
| **Reel (30s)** | **20** | **13** | **1.10 cues/sec** |

The reel is now denser than the long cut — which is correct: a reel should be punchier.
Before the fix its SFX count was **0**.

---

## Fault 3 — The visual-understanding layer is silently disabled

### Evidence

```
18:31:36 | app.providers.vision | vision captioner unavailable (No module named 'transformers')
                                  — visual descriptions skipped
```

### Root cause

`app/providers/vision/__init__.py` catches the import failure and returns `None`, so the
Florence-2 captioner never loads and the AI plans reels **without any description of what is
on screen**. Best-effort by design, but it degrades quality invisibly.

### Status — NOT fixed

`pip install transformers` failed mid-download (`IncompleteRead`). The cause turned out to be
Fault 4. Retry after freeing space on `C:`, or after confirming pip's cache/target is on `D:`.

`FlorenceCaptioner` already writes weights to `backend/models/vision` via `cache_dir`, so it
respects the project-folder rule once it can install.

---

## Fault 4 — `C:` is 100% full (the reason installs kept "failing on the network")

Not part of the reported symptom, but it wasted a lot of this session and will keep breaking
things, so it is recorded here.

```
Drive   Used_GB   Free_GB   Total_GB
C        166.6       0.0      166.6      <-- zero
D       1200.5     662.5     1863.0
```

**What it looked like vs what it was:**

| Symptom | Assumed cause | Actual cause |
|---|---|---|
| `winget install` sat at **0 bytes for 13 minutes** | slow/blocked network | out of disk |
| `pip install transformers` died `IncompleteRead` | flaky connection | out of disk |
| Assembling a 1.5 GB download failed | corrupt parts | `No space left on device` |

The session scratchpad lives under `C:\Users\...\AppData\Local\Temp`, so anything staged there
dies once it grows past the ~1.6 GB that was free.

**Rule going forward (founder's instruction):** every AI model, runtime and download lives
**inside the project folder on `D:`**, and **nothing of the user's is ever deleted to make
room**. See `docs/LOCAL_LLM_OLLAMA.md` for the pinned paths.

Biggest consumers found on `C:` (for the founder to decide about — no action taken):
Docker 24.8 GB · `AppData\Local\Programs` 3.6 GB · npm-cache 2.7 GB · pip cache 0.4 GB.

---

## Fault 5 — Every multi-clip render died in the concat (found by the end-to-end test)

Found only once faults 1 and 2 were fixed and a **real** reel could finally be rendered. This
is exactly what the end-to-end run was for — the unit tests mock ffmpeg, so they could never
have caught it.

### Evidence

The render failed at `plan_compiler._ffmpeg_cut_concat` with a bare `CompileError("concat
failed")`. ffmpeg's own stderr was being swallowed (`capture_output=True`, never logged), so
the log said nothing useful. Running the identical command by hand, changing **only the output
filename**:

```
concat_ok.mp4        rc=0
concat_bad.mp4.part  rc=FAIL
    Error initializing the muxer for ...concat_bad.mp4.part: Invalid argument
```

### Root cause

`VideoService._prepare_source` writes the cut to `cut_<key>.mp4.part` and `os.replace`s it
into place only on success — a deliberate atomic write, so a killed render can't leave a
half-written cut in the cache. But **ffmpeg picks its output format from the extension**, and
`.part` is not a format.

So the concat could never succeed, which failed **every** timeline render whose video track
had more than one clip — that is, **every reel, and every full montage with silence gaps cut
out**. Pre-existing and unrelated to Fault 2; it was simply hidden behind the dead LLM, since
with zero reel plans nothing ever reached the renderer.

### Fix

Pass `-f mp4` so the muxer never depends on the caller's filename, and **log ffmpeg's stderr
on failure** — the missing stderr is why this cost an hour instead of a minute.

Guarded by `backend/tests/video/test_cut_concat_part_suffix.py`, which asserts the output
muxer is named explicitly and uses the real caller's `.part` filename shape.

---

## End-to-end verification (2026-08-18)

Run against `ae6267b8-…` — **the very source that produced zero reels on 2026-08-17**, same
stored understanding artifact, now with the local Ollama brain:

```
REEL PLANS: 2
  reel 1: بيزنس تراك أكيد؟   dur=18.1s  sfx=6  graphics=4  captions=11
  reel 2: الكورس من طنطا      dur=20.2s  sfx=9  graphics=4  captions=12
```

Then a full render of reel 1:

```
STATUS: completed | stage: Done | error: none
OUTPUTS: /media/videos/captioned_aac1635e-…_music.mp4
```

Every stage left its intermediate file — captions → `_ov` (graphics) → `_sfx` → `_music`.
And the sound is provably **in the audio**, not just in the JSON:

```
_ov  audio md5 = 18a54f260ea377f48711a11e298fbbd4   (before the SFX pass)
_sfx audio md5 = 419c9eac869788180a2a5aceb07aaf44   (after)
```

Different hashes = the effects were genuinely mixed into the audio track.

---

## Files changed

| File | Change |
|---|---|
| `backend/app/modules/video/plan_compiler.py` | `compile_plan` takes optional `montage`; merges sfx / graphics / effects / fx / music instead of `sfx=[]` |
| `backend/app/modules/video/service.py` | reel loop computes `_plan_full_montage` for each reel's cut and passes it |
| `backend/tests/video/test_plan_compiler_montage.py` | **new** — the fix + the Director-path guard |
| `backend/tests/video/test_source_service.py` | new pipeline-level regression test; existing `flaky_compile` double accepts `**kw` |
| `backend/app/modules/video/plan_compiler.py` | **Fault 5:** concat passes `-f mp4`; ffmpeg stderr is logged on failure |
| `backend/tests/video/test_cut_concat_part_suffix.py` | **new** — guards the explicit muxer against the `.part` filename |

---

## Still open

- [x] ~~End-to-end proof~~ — **done**, see the verification section above: 2 reels planned by
      the local model, one rendered to a finished MP4, SFX confirmed present in the audio.
- [ ] **New Gemini key** (founder) — cloud fallback; the old one is permanently suspended.
      Not blocking any more: Ollama covers the primary path.
- [ ] `pip install transformers timm einops` to switch the vision captioner back on (Fault 3).
- [x] ~~Whisper runs on the CPU~~ — **wrong diagnosis, corrected 2026-08-18.** Whisper does
      **not** use `torch`; it runs on **ctranslate2**, which has its own CUDA build and the
      `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` wheels already installed. Measured through the
      app's own code path: `large-v3`, `device=cuda`, `compute=float16`, **108 words from a
      40.5 s clip in 23.8 s — 1.70x realtime**. (A raw `faster_whisper` call *does* fail with
      `cublas64_12.dll is not found`, but only because it skips
      `whisper_asr._register_cuda_dll_dirs()`, which the app always calls. Don't benchmark
      around the app and conclude the app is broken.)
- [ ] `torch` is CPU-only (`2.12.1+cpu`). This affects **only the Florence vision captioner**,
      not Whisper. Worth a CUDA wheel once Fault 3 is unblocked — see `[[hardware-gpu]]`.

---

## Follow-up pass — the remaining faults, closed (2026-08-18, same day)

**Fault 3 (vision) — root cause was the requirements file, not a missing install.**
`requirements-media.txt` listed `transformers` with **no version bound**, so `transformers 5.15`
got installed. Florence-2 ships remote code written for the 4.x API and dies on 5.x with
`'Florence2LanguageConfig' object has no attribute 'forced_bos_token_id'`. The factory in
`app/providers/vision/__init__.py` **catches everything and returns `None`**, so the app kept
planning videos half-blind while logging one INFO line. Pinned to `transformers<5` (verified on
4.49.0) **with the reason written into the requirements file** so the next `pip install -U`
can't silently re-break it. Florence now loads and captions real frames
(`"a man sitting at a desk in an office"`).

**Fault 5 (torch) — real, but it was never about Whisper.** Whisper runs on ctranslate2 and was
already on the GPU at 1.70x realtime. `torch` being CPU-only cost the **vision captioner**:
**22.2 s/frame**. The plain PyPI wheel is CPU-only, and `--index-url .../cu124` silently
resolved back to `+cpu` because no cu124 wheel exists for torch 2.13 — the driver here is 12.6,
so `cu126` is the right index. With `torch==2.13.0+cu126`: `cuda=True`, `float16`,
**6.0 s/frame — 3.7x faster**.

**Startup gap — created by this work, then closed.** Flipping `DEFAULT_LLM_PROVIDER=ollama`
while Gemini is suspended made Ollama the *only* brain, but it was running purely because it
had been started by hand. A reboot would have reproduced the original outage exactly.
`scripts/serve.ps1` now starts Ollama as a first-class step: pins `OLLAMA_MODELS`/`HF_HOME`
inside the project, skips if already up, waits for readiness, and pulls the configured model on
first run.

**Disk (fault 4) — 3.1 GB freed without deleting anything.** npm and pip caches were *moved*
to `runtime/caches/` on `D:` (robocopy `/MOVE`) and both tools reconfigured to write there from
now on. `C:` went from 0 B to ~6.7 GB free. The founder's own files and Docker data were left
untouched — freeing more is their call.

### Final state, verified end-to-end

```
LLM: ollama / aya-expanse:8b
PLANNED 3 reels in 19.4s
REEL: اختار البيزنس تراك بثقة | 11.3s | sfx=5
RENDER: completed in 62s -> captioned_c6d0febd-…_music.mp4
```

**109 tests pass.** Whisper `large-v3` cuda/float16 at 1.70x realtime; Florence-2 cuda/float16
at 6.0 s/frame; reels planned, compiled with SFX, and rendered to finished MP4s.
