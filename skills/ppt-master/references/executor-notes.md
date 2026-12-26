> See [`executor-base.md`](./executor-base.md) for the shared Executor core.

# Executor Speaker-notes Branch

After all `svg_output/` pages exist (and any inline expansions complete), use this branch to generate or validate `notes/total.md` before `project_manager.py quick-verify` when Speaker Notes is enabled.

**Trigger**: Speaker Notes enabled (Guided Mode: `design_spec.md §I`, missing legacy defaults enabled; Quick Mode: agent enabled notes or narration). Narration requires notes; when disabled, skip this branch and create no `notes/total.md`.

## 1. Complete Speaker-notes Document

Write the whole deck to `notes/total.md` in one batch: `# <number>_<page_title>` per page (`# Slide <number>` valid for pre-roster scripts), separated by `---`. Only the heading is stripped before TTS — `notes_to_audio.py` reads the body verbatim, so write pure spoken prose only (no bullets, stage tags, labels, or duration lines). Keep one language unless bilingual is confirmed (then keep identical order with a blank line; audio-bound notes stay monolingual unless both should be read aloud). Spell out symbols/digits when literal TTS would misread them (e.g. "sixty-eight percent" for "68%").

**Pre-SVG narration branch**: if `notes/total.md` already exists from any [`video-design.md`](./video-design.md) §3 pre-SVG path (supplied final/literal script, Guided Mode self-authored recorded/self-running narration, or Quick Mode direct narrated video), validate instead of regenerating. Preserve every word/segment of a final/literal script; agent-authored pre-SVG narration (either mode) may be repaired before audio only for final-SVG mismatches.

**Length follows content**: typically 2–5 natural sentences (shorter on anchor pages, fuller on dense pages). Never pad, repeat, or drop meaning just to hit a duration target.

## 2. Final-SVG Grounding and Coverage

**Hard rule — final SVG is the visible page authority**: read every finalized `svg_output/<slide>.svg` in order alongside the plan/sources; never draft from the outline alone.

Internally inventory each slide's title/subtitle and every information-bearing direct-root `<g id>` (including structured slots) so every unique claim, evidence, relationship, or qualifier enters the narration (reverse the check for a pre-SVG script: every visible claim must match its script segment, repairing the visual page or plan rather than a literal script):
- Text blocks / comparisons / processes: retain every distinct fact and link; weave short items causally or comparatively.
- Charts / tables / KPIs: speak the takeaway, decisive numbers/trend, comparison basis, implication, and material uncertainty — not every cell or tick.
- Quotes / semantic visuals: keep the key clause and attribution; explain visuals only from SVG + plan/sources, never guessed from pixels.
- Omit static framing (backgrounds, decoration, chrome, page numbers, Master/Layout atoms); mention footers/sources only when attribution or uncertainty changes the argument.
- Fact-check and avoid verbatim recitation: verify rankings, comparatives, scope caveats, status, source IDs, and named subjects against both the final SVG and `sources/` (never invert claims or conflate scopes; fix any slide contradicting confirmed sources before finalizing notes, keeping literal scripts verbatim), and synthesize in natural spoken prose rather than reading slides verbatim.

Flow in intended speaking order (claim → evidence/mechanism → implication/bridge), never vocalizing IDs, coordinates, colors, icons, or "this card shows".

## 3. Reading Mode and TTS

| `consumption_mode` | Notes emphasis |
|---|---|
| `text` | Interpret and connect a self-contained page; synthesize every distinct group |
| `balanced` | Link visible claim and evidence, explain trade-offs, bridge forward |
| `presentation` | Carry reasoning, context, and detail intentionally kept off sparse slides |

Put transitions naturally in the opening sentence. Return to Guided Mode Step 7 or `quick-generate.md` §4 (`quick-verify` splits `notes/total.md` and verifies coverage automatically).
