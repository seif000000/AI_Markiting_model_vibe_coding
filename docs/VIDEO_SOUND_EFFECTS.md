# Sound-Effects Timeline (CapCut-style SFX)

_Added 2026-07-13._ A visual, drag-and-drop **sound-effects track** for the Video Studio:
drop clips from a library onto a timeline under the video, move them, tune each one's
volume, then re-render to **mix them into the video's audio** — keeping the burned
captions/effects untouched. 100% free & local.

## Parts

### 1. Library — starter pack + your uploads
`backend/app/modules/video/sfx.py`
- A **starter pack** of 8 clips ships in the repo at **`backend/assets/sfx/`** — synthesized
  with ffmpeg (sine/noise), so there's **no licensing and no download**: `pop`, `click`,
  `ding`, `bell`, `boom`, `whoosh`, `riser`, `swoosh`.
- On first use they're copied into `storage/sfx/` (served via the existing `/media/` mount).
- The user can **upload their own** clips (`wav/mp3/m4a/aac/ogg`); they land in the same
  folder and appear right after the starter pack.

### 2. API (under `/projects/{id}/video`)
- `GET  /sfx` → `{ sfx: [{ id, name, url, duration, builtin }] }` — the library.
- `POST /sfx` (multipart `file`) → add a clip, returns its item.
- `POST /jobs/{id}/recaption` → now also accepts `sfx: [{ file, start, volume }]` alongside
  the edited caption lines. Stored on the recipe as `sfx_cues`.

### 3. Mixing (`composer.mix_sfx`)
A **cheap 2nd ffmpeg pass** after the caption render:
- The **video stream is copied** (`-c:v copy`) — captions/reframe/effects stay byte-for-byte,
  no re-encode, so it's fast.
- The **audio is rebuilt**: original voice `[0:a]` + each SFX delayed to its start
  (`adelay`) and scaled (`volume`), summed with `amix` (`normalize=0` so the voice stays at
  full level), length clamped to the video (`duration=first`).
- Best-effort: if a cue/ffmpeg fails, we keep the un-mixed video (a bad clip can't lose the
  whole render).

```
ffmpeg -i captioned.mp4 -i sfx1 -i sfx2 \
  -filter_complex "[1:a]adelay=500:all=1,volume=1.0[s1];
                   [2:a]adelay=2000:all=1,volume=0.8[s2];
                   [0:a][s1][s2]amix=inputs=3:duration=first:normalize=0[aout]" \
  -map 0:v -c:v copy -map [aout] -c:a aac -movflags +faststart out.mp4
```

### 4. Timeline UI (`frontend/src/components/sfx-timeline.tsx`)
Lives in the caption editor (upload flow), below the captions:
- **Palette** of library chips — ▶ preview, drag onto the track, or **＋** to drop at the
  playhead. **⬆ upload** adds your own.
- **Track** = the video's duration. Drag a chip on to place it at that time; a live
  **playhead** mirrors the `<video>`; clicking empty track **seeks** the video.
- **Placed clips** are draggable to reposition, click to select → **volume** slider +
  **🗑 delete**.
- The single **"أعد الرندر بالتعديلات"** button re-renders captions **and** sound together.

## Extending the starter pack
Drop more `.wav/.mp3` into `backend/assets/sfx/` (committed) or `storage/sfx/` (local only),
or upload from the UI. Friendly Arabic labels for bundled names live in
`_STARTER_LABELS` in `sfx.py`.

## Limits / next
- Placement snaps to wherever you drop (no snap-to-caption yet).
- One shared library per install (not per-workspace) — fine for a single team; scope it by
  workspace later if needed.
- Mixing is a real 2nd pass (~seconds); it only runs when at least one SFX is placed.
