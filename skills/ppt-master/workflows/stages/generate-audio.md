---
description: Shared post-processing stage for narration audio, PPTX embedding, PowerPoint video delivery, and triggered sound mixing.
---

# Generate Audio Stage

> Shared narration stage, run after the owning route's notes step. Edge, ElevenLabs, MiniMax, and timestamp-capable CosyVoice produce per-slide audio/SRT pairs; Qwen and OpenAI are audio-only. The caller owns final PPTX integration. Context-independent: it reads `notes/*.md` and the selected voice catalog, chooses no route, and patches no slide design. Tool behavior, prerequisites, keys, and every flag are documented in [`narration.md`](../../scripts/docs/narration.md).

**Trigger** — Quick Mode and Edit Native PPTX select narration by request or active context. Guided Mode requires `Narration Audio` enabled in `design_spec.md` §I (update the outcome and provenance for a later request).

**Hard dependency — speaker notes**: complete per-slide notes (`notes/*.md` — split from `notes/total.md` during Quick Mode §4 or Guided Mode Step 7 `quick-verify`, or `notes/<svg-stem>.md` keyed by output page in Edit Native via `page_plan.json` where copies inherit source notes) must exist before entry. Missing notes return to the owning runtime (Generate: notes branch + `total_md_split.py`; Edit Native: [`edit-native-pptx`](../profiles/edit-native-pptx.md) §4 — never run `total_md_split.py` on a round-trip workspace).

## When to Run

- One note → one audio file (plus SRT on provider-timed paths); never substitute one long track or automatic splitting (SRT bound to an existing recording does not enter TTS; final/literal notes synthesize verbatim with source SRT timecodes as pacing evidence only).
- Dominant language governs voice locale; optional native video export runs only via `powerpoint_video.py` on Windows PowerPoint 2016+ (slideshow capture is an explicit manual Windows handoff, never an automatic fallback; direct MP4 sound mixing also requires `ffmpeg` + `numpy`).

---

## Step 1: Determine the deck's language

Infer `zh` / `en` / `ja` / `ko` / … from the notes without a detection script. For Chinese choose `zh-CN` (default), `zh-TW`, or `zh-HK` from context. If unclear, Quick Mode and direct Edit Native PPTX use the best supported default; Guided Mode (or confirmed Edit Native PPTX) may ask in Step 3.

---

## Step 2: Choose audio backend and pull the voice catalog

Default to **edge** unless the user asks for a cloud provider, higher-quality cloud narration, or a cloned voice.

```bash
python3 "${SKILL_DIR}/scripts/notes_to_audio.py" --list-voices --locale <locale>
python3 "${SKILL_DIR}/scripts/notes_to_audio.py" --provider <elevenlabs|minimax|qwen|cosyvoice|openai> --list-voices
```

From the catalog, pick **3–6 candidates** covering both genders when available and matching the deck's actual content, audience, and pacing: for `edge` prefer `COMMON_VOICES`; for ElevenLabs prefer existing account voices (never override a supplied `voice_id`); for OpenAI pick from its built-in list or a supplied recording-based `voice_...` ID (prompt-designed voices are unsupported); for MiniMax / Qwen / CosyVoice (`--list-voices` prints no catalog) use a supplied cloned `voice_id` (never attempt cloning here) or documented system voice ID; for CosyVoice subtitles use a timestamp-capable model/voice pair (`--cosyvoice-audio-only` only when no page-local SRT is needed). For the Step 3 prompt only, describe each candidate in one localized line (`gender · tone · fit`) with the exact voice identifier (`--voice` ShortName for `edge`; `--voice-id` for cloud providers).

---

## Step 3: Resolve generation settings

**Quick Mode & direct Edit Native PPTX — no settings prompt**. Apply explicit values and resolve the rest from the recommendations below (keep video off unless requested). When embedding is wanted (default unless the user asks for audio files only): Generate embeds via Step 4 `2B` and mixes resolved sound cues on direct video if `powerpoint_video.py --check` succeeds; Edit Native PPTX stops after Step 4 `# 1` audio synthesis, returns to [`edit-native-pptx`](../profiles/edit-native-pptx.md) §5 for `--roundtrip --recorded-narration audio --use-narration-timings`, and runs native video (`2D`) only if requested and `--check` succeeds (human-audited slideshow capture whenever transition/object sound cues must survive in MP4). Explicit slideshow capture stops at the capture-ready PPTX until the user supplies the recording. Require timestamp support only for cue sync or subtitle delivery.

**Guided Mode (or when Edit Native confirmation was requested) — one mandatory interaction**. Resolve all five decisions in a single message with one recommendation each. Run `powerpoint_video.py --check` before offering automatic video export (an explicit slideshow-capture choice skips the check and uses the manual handoff). **Cloned-voice fast path**: when the user mentioned a cloned voice or "my own voice", in any language, with a `voice_id`, skip the recommendation list, pin the named provider and `voice_id`, and confirm only rate + embed + video. "Embed" means SVG re-export for Generate or `svg_to_pptx.py --roundtrip --recorded-narration audio` for Edit Native.

**One-shot prompt contents** (in the user's chat language, one recommended value per item, allowing a single "OK" or targeted overrides): (1) dominant language & locale + recommended **Provider** with reason; (2) numbered **Voice** candidates (`[1]..[N]`, marking one recommended, plus free entry); (3) **Rate / style** default; (4) **Embed audio in PPTX** (default Yes with recorded slide timings); (5) **Video export** (native Windows PowerPoint 2016+ if `--check` succeeded, or explicit live slideshow capture to preserve actual playback audio).

**Recommended-value rules**: mode — `edge` by default, the user's named provider/voice otherwise; never recommend audio-only providers/modes (Qwen, OpenAI, CosyVoice audio-only) when page-local SRT, subtitle animation, or video subtitles are needed. If the user insists, state that only audio is delivered. Voice — the Step 2 candidate that best fits the tone. Rate — edge `+0%`; `-5%` for dense notes (>4 long sentences per page), `+5%` for short tight notes, anything beyond needs a stated reason; cloud providers keep defaults unless asked. Embed — yes unless the user has a customized PPTX they do not want overwritten. Video — native encoding when `--check` succeeds (except Edit Native when transition/object sound cues must survive in MP4, where human-audited slideshow capture is required); slideshow capture otherwise only on explicit choice; when automation is unavailable, deliver the narrated PPTX and never switch to screen recording or a third-party renderer.

---

## Step 4: Execute (no further interaction)

`notes_to_audio.py` runs a blocking notes preflight (every expected note exists, is readable, and contains spoken text); on exit `2`, inspect the error — missing/empty notes return the caller to notes generation (never continue with partial audio), while invalid CLI arguments fix the invocation. Run sequentially, never bundled; fix missing dependencies or API keys and re-run without swallowing errors.

```bash
# 1. Generate audio (one provider form; flags in narration.md).
#    Edit Native PPTX runs # 1 only here (stop here if user requested audio-only),
#    then returns to profiles/edit-native-pptx.md §5 for --roundtrip embedding
#    before optional 2C/2D/2F (never 2A, 2B, or 2E).
python3 "${SKILL_DIR}/scripts/notes_to_audio.py" <project_path> --voice <ShortName> --rate=<rate>
python3 "${SKILL_DIR}/scripts/notes_to_audio.py" <project_path> --provider <elevenlabs|minimax|qwen|cosyvoice|openai> --voice-id <id> [provider model flag]

# 2A. Only when narration-cue sync is selected and page SRT + animations.json exist
python3 "${SKILL_DIR}/scripts/narration_sync.py" animations <project_path> --inherit-motion-from "<base_postflight_report>" --narration-start-floor 0.8 --narration-padding 0.5 --force

# 2B. Generate only, when embedding. Quick Mode adds --quick-generate to --draft.
#     Repeat active non-motion base flags (e.g. --native-charts-and-tables,
#     --reflow-text / --no-merge, --image-sizing display). For a native-export
#     sound mix, add --conversion-trace <final_narrated_trace> under validation/.
#     Use the published base report, since staging replaces the preview.
python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --draft --recorded-narration audio --narration-start-floor 0.8 --narration-padding 0.5 --inherit-motion-from "<base_postflight_report>"
#     For narration-independent custom motion add --animation-config animations.json.
#     For static delivery replace inheritance with --no-animations and repeat --kiosk if active.
#     Repeat the base delivery checks (Quick Mode §4 or Guided Mode Step 7 bounded check).
#     Review fresh previews. Omit both --odp flags without Impress. Without a renderer skip preview and omit --pdf too.
python3 "${SKILL_DIR}/scripts/pptx_preview.py" "<project_path>/validation/preview/draft.pptx" --odp --json
python3 "${SKILL_DIR}/scripts/pptx_delivery_check.py" "<project_path>/validation/preview/draft.pptx" \
  --pdf "<project_path>/validation/preview/draft.pdf" --odp "<project_path>/validation/preview/draft.odp" \
  --receipt-out "<project_path>/validation/preview/delivery_receipt.json" --json
#     Resolve any blockers and repeat 2B. Publish only the verified narrated draft.
python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft
#     Use the published path as <final_narrated_pptx> below.

# 2C. Only when page-local SRT exists
python3 "${SKILL_DIR}/scripts/narration_sync.py" subtitles <project_path> --pptx <final_narrated_pptx> --force
#     <final_narrated_pptx>: absolute, or an existing path as given, else relative to <project_path>

# 2D. Optional native video through installed Windows PowerPoint
python3 "${SKILL_DIR}/scripts/powerpoint_video.py" <final_narrated_pptx> -o <raw_powerpoint_video.mp4>

# 2E. Only when final resolved motion has sound cues and direct MP4 delivery is selected
python3 "${SKILL_DIR}/scripts/video_sound_mix.py" <project_path> --pptx <final_narrated_pptx> --trace <final_narrated_trace> --video <raw_powerpoint_video.mp4> -o <final_mixed_video.mp4> --stem-output <final_sfx_stem.wav> --report-output <sound_mix_report.json> --force

# 2F. Only when page-local SRT exists: align against the final delivery video (mixed, captured, or raw) in authoritative output roster order
python3 "${SKILL_DIR}/scripts/video_subtitles.py" <project_path> --video <final_delivery_video.mp4> --language <language> --force
```

**Mandatory when narration-cue sync is selected — semantic animation context**: before writing or refreshing `narration_timing.json`, confirm the active context holds the current top-level SVG group IDs and visible group-content semantics for every affected page; reuse it without rereading when complete and still matching `svg_output/`, otherwise read only the missing or stale pages read-only. Combine those semantics with the page SRT topics/timestamps and `animations.json` — group order alone is not a semantic mapping, and the positional fallback's warning is required repair. Preserve the title reveal decision from the custom-animation pass: assign a title group a `cue` only when the user or the motion plan explicitly chose `narration-cued`; never infer it because notes mention the title.

| Sidecar state | Narrated export |
|---|---|
| `narration_animations.json` exists and cue sync is selected | Use it |
| Only canonical `animations.json` exists and cue sync is selected | Block until synchronization creates the derived sidecar |
| Canonical `animations.json` exists and motion is narration-independent | `--animation-config animations.json`; claim no object sync |
| Both absent | No sidecar; inherit the base report's deck motion |

Pacing defaults are `narration_start_floor=0.8` s and `narration_padding=0.5` s without a confirmation question unless the user supplies values. For Qwen, OpenAI, or explicit CosyVoice audio-only mode, embed/export normally but skip `narration_timing.json`, `narration_sync.py animations`, SRT merge, and final-video subtitle alignment; pass canonical narration-independent motion explicitly when present; a native-export sound mix may still run from page audio. Never present missing subtitle artifacts or object sync as generated.

**Explicit slideshow capture**: desktop Windows PowerPoint plays the final narrated PPTX full-screen from the beginning with automatic timing; capture only the deck frame and one application/system-audio source with mic, UI, pointer, and notifications absent; trim short head/tail handles; human-check streams, narration, every cue once, complete motion, and no dropped frames. The capture has no machine cue receipt and never enters `video_sound_mix.py`. If the host cannot capture, report only the capture-ready PPTX handoff; align page SRT against an accepted capture and append one compact `workflow_log.py` note. If native video export fails, keep the narrated PPTX as the successful upstream artifact and report the video failure separately. Subtitles stay external SRT and are never burned in.

| Caller | After audio generation |
|---|---|
| Generate PPTX | Run 2A–2F as triggered. Use the published narrated PPTX for subtitles, native video with cue mixing, or explicit slideshow capture |
| Edit Native PPTX | Return to [`edit-native-pptx`](../profiles/edit-native-pptx.md) §5 and export with `--roundtrip --recorded-narration audio --use-narration-timings`; per-object cue sync and trace-based sound mixing are Generate-only (raw `powerpoint_video.py` MP4 may omit transition/object sound cues — report cue sound unverified if kept, and use human-audited slideshow capture whenever transition/object sound cues must survive in video) |

---

## Step 5: Completion report

Report one concise summary covering only active artifacts: (1) audio count & `<project_path>/audio/*`, `audio/manifest.json`, provider/voice/rate, and page-local SRT count (or "no page-local SRT" on audio-only paths); (2) for narrated object animation, SVG semantics reuse/reread, coverage, fallback count, and active motion config state; (3) caller integration result (narrated PPTX path or "audio only" — if embedding was skipped, point back to Step 4's caller-specific export command rather than a stripped shortcut); (4) when video ran, raw vs mixed MP4 (with SFX stem, cue count, `video_sound_mix.py` receipt) or slideshow-capture handoff/human-audit status (never a mix receipt), plus `audio/total.srt` and aligned delivery SRT paths when produced.
