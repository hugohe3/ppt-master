# Page Transitions & Per-Element Animations

Execution contract for generated-PPTX **page transitions** and **per-element object animations**, including deterministic Morph pairing: defaults, sidecar semantics, anchor selection, validation, and package read-back.

## Capability Menu — Open Here

Motion is several separate capabilities, not one dial; two of them are decided while pages are still being authored, so read this before the page plan is frozen.

| What the deck needs | Reach for | Decided at |
|---|---|---|
| A generic deck-wide entrance build | `-a auto` uses entrance presets; the default `after-previous` Start uses fixed `--animation-stagger` timing, not narration cues | Export; §2, §4 |
| An object changes role within a page | Keep independently changing units and any separate click source addressable while drawing; an `animations.json` sidecar binds enter, emphasize, move, exit, order, and timing | Page authoring, then §2, §4, [`customize-animations`](../workflows/stages/customize-animations.md) |
| Object reveals synchronized to recorded narration | Narration-cue sync derives `narration_animations.json` from `animations.json`, page-local SRT, and `narration_timing.json`; `-a auto` alone does not | Audio stage; [`generate-audio`](../workflows/stages/generate-audio.md) |
| A continuous action — slide-in, flip, camera push-in, progressive reveal, camera pan | **Morph: author the action as two static pages**, then select Morph and add explicit pairs when identity must be deterministic; the difference between two editable slides *is* the animation | **Page authoring (Step 6), then motion post-processing** — §2.1, §3.1 |
| Ambient motion behind a fixed foreground | Group the moving image or atmosphere layer and frame both ends of the preset `path_*` travel | Page authoring, then §4.1 |
| Carousel, counting numerals, parallax depth, click-to-reveal | §4.2 illustrates recurring combinations of page states, paths, and shape triggers | Page authoring and motion pass |
| Unattended looping playback | `--auto-advance <seconds>`, optionally with `-t none`; add `--kiosk` when the show must loop and ignore clicks (signage, a touch guide navigated by its own buttons) | Export; §3 |
| A transition or object animation needs an audible cue | Optional `transition.sound` or object `sound`, selected only after the visual solution is complete and synced from the global library; a narrated MP4 uses either the verified native-export mix or explicit slideshow capture, never both | Post-motion; §2.2 |
| Nothing should move | `-t none` and per-element `none` | Export; §1 |

**Hard rule — Morph geometry is an authoring decision; pairing is a later execution decision**: export cannot invent endpoint states. Author both consecutive pages during the selected route's page authoring. For deterministic identity expose each endpoint as a compatible direct-root group and declare the pair in `animations.json` (§2.1); ids and geometry may differ. `-t morph` without pairs leaves matching to PowerPoint's heuristic.

Per-element animation is opt-in (§1); choose motion per page from its communication job.

---

## 1. Defaults

| Layer | Default | Why |
|---|---|---|
| Page transition | CLI `fade`, 0.4s (the public Python builder keeps its legacy 0.5s) | Calm baseline |
| Per-element animation | **`none` (off)** | A page appears as a whole; opt in with `-a auto` or one explicit `entrance_*` / `emphasis_*` / `path_*` / `exit_*` key |
| Sound effects | **`none` (off)** | No global sound is copied and no `<project>/sounds/` exists until a resolved cue selects one |

To regenerate with different settings, rerun the final checker when its report is absent or stale, then rerun `svg_to_pptx.py` on the same `svg_output/`; the authoring LLM reruns only for SVG repair. `-s final` is diagnostic only.

---

## 2. Custom Object-Level Animation

`-a auto` enables generic entrance reveals deck-wide with no config. A specific lifecycle — enter, move, emphasize, exit — uses the optional `animations.json` sidecar: the SVG stays the visual source, the custom stage may regroup, rename, and re-bound anchors without changing visible output, and the sidecar controls PPTX behavior.

**When the custom stage runs**: run [`customize-animations`](../workflows/stages/customize-animations.md) when `animations.json` exists, when the user asks to tune order/effects/timing/object reveals, when the effective Custom Animations outcome in `design_spec.md §I` is enabled, or when Quick's active-context Custom Animations decision is enabled. A §IX `Motion suggestion` informs an active pass but never triggers it.

**Hard rule — semantic anchors before object-targeted entries**: derive motion units and duties from page meaning and narration, regroup coarse or fragmented Slide-local content without changing appearance, and target only post-regroup top-level ids.

```bash
python3 skills/ppt-master/scripts/animation_config.py list-groups <project>   # real anchors after regrouping
python3 skills/ppt-master/scripts/animation_config.py scaffold <project>      # neutral editable scaffold (effect: none, {} placeholders)
python3 skills/ppt-master/scripts/animation_config.py validate <project>      # before export
python3 skills/ppt-master/scripts/svg_to_pptx.py <project>                    # reads <project>/animations.json automatically
```

Sparse sidecar (unlisted slides inherit resolved defaults):

```json
{
  "version": 1,
  "slides": {
    "03_threshold": {
      "groups": {
        "risk-marker": {
          "effects": [
            { "effect": "entrance_fade", "order": 1, "duration": 0.25 },
            { "effect": "path_right", "effect_options": { "relative": true }, "order": 2, "duration": 0.7 },
            { "effect": "emphasis_teeter", "order": 3, "duration": 0.45 },
            { "effect": "exit_fade", "order": 4, "duration": 0.3 }
          ]
        }
      }
    }
  }
}
```

**Contract**: `slides` keys are SVG stems and `groups` keys are top-level `<g id>` anchors.

| Element | Rule |
|---|---|
| Populated group | Either the legacy single-effect object or `{ "effects": [row, …] }`, never both |
| `{}` | A neutral placeholder |
| Legacy `effect: none` | Removes the group from the sequence |
| Row fields | `effect`, `order`, `delay`, `duration`, `trigger` / `trigger_shape`, `effect_options`, plus `repeat_count`, `repeat_duration`, `auto_reverse`, `rewind`, `accelerate`, `decelerate`, `bounce_end`, `restart`, `after_effect`, and `sound` |
| Inheritance | Unlisted slides and omitted fields inherit `defaults` and then the CLI |
| `--animation none` | Disables all per-element animation |
| `--no-animations` | Also removes transitions |

**Timing contract**: A `with-previous` row measures `delay` from its beat's start, before the leader's own delay. Repeat the leader's delay to start together; use `leader delay + Δ` to trail by Δ. `after-previous` waits for every earlier row in the click group to finish.

The complete field grammar, inheritance, and validation are [`pptx-animations.md`](../scripts/docs/pptx-animations.md) §8; `pptx_animations.py --describe <effect>` prints each effect's exact options.

### 2.1 Deterministic Morph Object Pairing

When one semantic object continues across adjacent slides, the destination slide declares forced-Morph pairs — separate from `groups` (Morph owns cross-slide identity; `groups` owns Animation Pane rows) — following Microsoft's [forced object-matching convention](https://support.microsoft.com/en-us/powerpoint/morph-transition-tips-and-tricks):

```json
{
  "version": 1,
  "slides": {
    "02_detail": {
      "transition": { "effect": "morph", "effect_options": { "morph_by": "object" }, "duration": 0.8 },
      "morph": { "from": "01_overview", "pairs": { "hero-image": { "from": "hero-overview", "to": "hero-detail" } } }
    }
  }
}
```

| Pairing rule | Detail |
|---|---|
| Owner | `morph` belongs to the destination; `morph.from` is the immediately preceding stem in export order |
| Source of pairs | `scaffold` never guesses identity — add pairs from the motion plan after inspecting final direct-root ids |
| Pair key | A stable identity whose `from`/`to` are unique direct-root `<g>` ids on the two slides, written without `!!` (export writes the Selection Pane name `!!<key>` on both); a root primitive with a static role marker is not pairable, neither is a `Native-ready=yes` chart or table — `--native-charts-and-tables` turns it into a graphicFrame and the pair fails at export — nor a `data-pptx-placeholder` slot on a structured page, which export rewrites into a layout placeholder; pair a Slide-local group there |
| Destination effect | A destination with pairs sets `effect: morph` explicitly (`morph_by` omitted or `object`; `word`/`character` rejected; a CLI override that changes the effect fails) |
| Chains | A middle slide may continue an object into another Morph under the same key |
| Uniqueness | One key never names two objects on a slide; one object never carries two keys; every `!!` key shared by adjacent Morph pages must be declared |
| Coexistence | Pairing coexists with in-slide animation and survives `-a none`; `--no-animations` disables everything |
| Verification | Export verifies every pair and fails rather than falling back ([`pptx-transitions.md`](../scripts/docs/pptx-transitions.md) §3.2) |

### 2.2 On-Demand Sound Selection

**Hard rule — select after motion, materialize after selection**: sound is not a Strategist resource and never appears in `design_spec.md`, `spec_lock.md`, or pre-SVG preparation. After the roster and motion solution are final, and only when a specific cue is selected: read the complete [`sound-vocabulary.md`](../templates/sounds/sound-vocabulary.md), choose one exact id for the auditory job, sync only that id, and reference the project-local `sounds/<namespace>/<file>.wav`. User audio already in the project is referenced by its project-relative path (`.m4a` / `.mp3` / `.wav` for objects, `.wav` for transitions). With no concrete cue job omit `sound` and create no `sounds/`.

```bash
python3 skills/ppt-master/scripts/sound_sync.py list --query <term>                       # optional exact filtering after the vocabulary is in context
python3 skills/ppt-master/scripts/sound_sync.py <project_path> <namespace>/<sound_id> [...]  # materialize only the chosen ids
```

`sound_sync.py` is the only library materialization path; the exporter never reads `templates/sounds/`, and sidecars store paths, not ids.

**Default — silence**: never add sound to demonstrate capability or for coverage; a sound supports a named transition, reveal, confirmation, warning, or gesture after that visual behavior is selected.

**Hard rule — PPTX and MP4 are separate deliveries**: sound fields and read-back prove the PPTX carries the cue, not that PowerPoint's encoder put it in the MP4. A narrated MP4 with cues follows `generate-audio` — mix from the final narrated trace plus final PPTX, or capture the live Slide Show with system audio, never both — and keeps gain/limiter settings out of `animations.json`.

---

## 3. Page Transitions

**Reference — page relationships**: choose from the relationship between adjacent pages and the tone of the change — relate (same object or space, directional advance, new section, deliberate break), diagnose the job, and coordinate direction, duration, and recurrence with reading order and narration.

| Page relationship | Candidate family |
|---|---|
| Ordinary continuation within one section | `fade` |
| Immediate change with no continuity to preserve | `none` or `cut` |
| Directional steps, timeline, or layer progression | `push` / `wipe`; `cover` / `uncover` for a visible overlay relationship |
| The same object or scene changes across adjacent pages | `morph`; §2.1 pairs for deterministic identity |
| Section opening, key reveal, or marked state boundary | `split` / `reveal` / `shape` / `flash` / `random_bars` |
| A repeated collection advances through one spatial frame | `pan` / `conveyor` / `ferris_wheel`; the §4.2 Morph carousel for deterministic cards |
| The viewpoint travels around or through a continuous space | `rotate` / `window` / `orbit` / `fly_through` |
| A stage, paper, or physical-page metaphor | `fall_over` / `drape` / `curtains` / `wind` / `prestige` / `peel_off` / `page_curl` / `airplane` / `origami` / `doors` |
| Breakage, collapse, or dispersal | `fracture` / `crush` / `dissolve` / `vortex` / `shred` |
| A geometric, timed, or textured reveal | `checkerboard` / `blinds` / `clock` / `ripple` / `honeycomb` / `glitter` / `comb` |
| A card, panel, gallery, or viewpoint visibly turns | `switch` / `flip` / `gallery` / `cube` / `box` / `zoom` |
| Unpredictability itself is requested | `random`; never for variety |

```bash
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> -t push --transition-duration 0.6
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> -t none
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> --auto-advance 5            # unattended playback
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> -t none --auto-advance 5
```

**Registry**: PowerPoint's complete Subtle, Exciting, and Dynamic Content gallery — 48 canonical keys (`pptx_animations.py --list`); old low-level names normalize to a native key plus options and are never selected for new output. `transition.effect_options` exposes each effect's real Effect Options (`pptx_animations.py --describe-transition <effect>`); `transition.sound` (a `.wav` synced under §2.2) may accompany `effect: none`.

| Flag | Meaning |
|---|---|
| `-t/--transition` | Default `fade`; `none` keeps an explicit auto-advance |
| `--transition-duration` | Default `0.4` |
| `--auto-advance` | Seconds, longer than the page's animation total; click still advances |
| `--kiosk` | Loop until Escape and ignore click/keyboard advance; only timings and hyperlinks move between slides |

**Hard rule — no silent downgrade**: an unknown effect, unsupported option, or invalid duration fails export and is never replaced by `fade`. Carrier XML, MCE fallbacks, and read-back: [`pptx-transitions.md`](../scripts/docs/pptx-transitions.md).

### 3.1 Morph — author an action as the difference between two pages

Morph tweens matched objects across consecutive slides, so any continuous action is two static pages plus Morph: duplicate the page, change one property, PowerPoint interpolates. Chain three or more pages for extend–hold–retract.

| Property change | Reads as |
|---|---|
| Off-canvas → on-canvas | Slide-in, drawer, card extending |
| Rotation | Flip, turn, hinge |
| A scaled image container | Camera push-in |
| A dropping scrim or growing cut | Progressive reveal |
| The same wide image at two `x` offsets | Camera pan (`#C2-01`) |

**Reference — continuity carriers**: prefer Morphing **meaning-carrying focal subjects** that earn attention — a progress or stage axis advancing to its current stop, a hero figure or equation handing into the next page's headline, a photograph pushing in or panning to a detail crop, or a diagram isolating one subsystem. Bare 2 px accent rules or header bars work only as secondary glue, never as the deck's primary Morph. One pair key can continue through a whole section (§2.1 Chains).

**Hard rule — matching needs compatible identity and topology, not identical geometry**: prefer §2.1 pairs; ids and visible state may differ, but both endpoints must resolve to the same top-level PowerPoint object kind and compatible container topology (shape↔shape, picture↔picture, or similarly structured group↔group — a shape and a picture, or a bare shape and a multi-child group, cross-fade instead of tweening). Never target a `data-pptx-replace-with="chart"` or `"table"` replacement container (native export compiles it to a GraphicFrame). Automatic Morph is heuristic.

**Give text somewhere to come from**: text present only on the second page can only fade in — place the next page's copy just below the canvas and the previous page's just above, so blocks slide through the frame. A wholly off-canvas endpoint is one direct-root `<g id>` with valid `data-pptx-bounds` and `data-pptx-morph-staging="true"`, explicitly paired when Morph stays enabled; the marker never excuses a partially clipped group. Declare identity through the destination's `morph` block, never `data-pptx-shape-name` (importer metadata, [`svg-effects.md`](./svg-effects.md) §6.6).

**Not supported**: Slide Zoom / Summary Zoom (build click navigation with `trigger_shape` or hyperlinks) and 3D — perspective, extrusion, and shear fail closed ([`svg-effects.md`](./svg-effects.md) §6.8); build the impression with offset, scale, overlap, and per-facet lightness.

---

## 4. Per-Element Animations

Off by default; enable deck-wide with `-a auto` (or one canonical key such as `--animation entrance_fade`) or per object via `animations.json`.

**Reference — object lifecycle**: decide what is visible before and after the audience's attention shifts, then match the preset family to that change.

| Page action | Native choices and useful controls |
|---|---|
| Hold a visible unit steady | No row under the normal `none` default (or legacy `effect: none` to suppress inheritance) |
| Introduce an absent unit | `entrance_*`, e.g. `entrance_fade`, `entrance_wipe` / `entrance_fly` (`direction`), `entrance_split`, `entrance_expand`, `entrance_stretch`, `entrance_dissolve`, `entrance_zoom`, `entrance_rise_up`, `entrance_peek` |
| Revisit or spotlight a visible unit | `emphasis_*`, e.g. `emphasis_grow_shrink` (`size`, `auto_reverse`), `emphasis_teeter`, `emphasis_flash_bulb`, `emphasis_bold_flash`, `emphasis_shimmer`, `emphasis_spin` (`amount`), `emphasis_change_fill_color` (`color`), `emphasis_change_font_color` (`color`) |
| Trace a trajectory within the page | `path_*`, e.g. `path_right` / `path_left` / `path_up` / `path_down` / `path_arc_right` (`relative`); preset travel is fixed — use two authored pages + Morph when exact registration is needed |
| Retire or replace a visible unit | `exit_*`, e.g. `exit_fade`, `exit_dissolve`, `exit_fly`, `exit_zoom`, `exit_wipe`, or `after_effect: {"type": "dim", "color": "#RRGGBB"}` / `"hide"` |
| Change one unit across multiple beats | `effects[]` gives the same group ordered successive duties, e.g. enter → move → emphasize → exit (§2) |
| Let the audience choose what to reveal | `trigger_shape` binds an animation row (`trigger: "on-click"`) to clicking a separate visible control group (§4.2) |

**Registry**: **203 native object presets** — `entrance_*`, `emphasis_*`, `path_*`, `exit_*` (`pptx_animations.py --list` prints the categorized keys; `--describe <effect>` prints exact options). Modes (`auto`, `mixed`, `random`) supply generic entrances only and never select emphasis, path, or exit. Full flags, grammar, and narration interactions: [`pptx-animations.md`](../scripts/docs/pptx-animations.md) §3, §8 and [`svg-pipeline.md`](../scripts/docs/svg-pipeline.md).

| Start (`--animation-trigger`) | Behavior |
|---|---|
| `on-click` | Presenter advances the main sequence (use when click-paced reveals are requested); forbidden with `--recorded-narration` |
| `with-previous` | One coordinated beat (for simultaneous cues or readable sibling waves via `delay`); stagger ignored |
| `after-previous` | Default click-free cascade between sequential beats with `--animation-stagger` |

A shared Start rhythm supports continuity across a slide (mix freely for simultaneous or presenter-controlled beats). Row-specific `trigger_shape` uses PowerPoint's separate Trigger → On Click of.

### 4.1 Slow ambient motion — the page that breathes

**Reference — ambient motion**: a slow `with-previous` `path_left` / `path_right` moves an independently grouped background image or atmospheric layer under stationary text and scrims. Because preset `path_*` travel is fixed (e.g. `0.25` canvas width), give full-bleed moving imagery matching overscan so both endpoints cover the frame — or use two authored pages + Morph when exact endpoint registration matters. With a fixed foreground (`#M1-07`, `#M1-10`, `#P1-09`) the scrim and cuts stay locked while the world drifts behind them.

### 4.2 Recurring recipes

- **Carousel** (Morph, §2.1/§3.1): hold a fixed row of card frames and rotate content through them one position per page, pairing each moving content unit; frames stay static and unpaired.
- **Odometer** (Morph or path): shift a vertical 0–9 strip behind a stationary window (`#M1-08`). Pair aligned states with Morph for exact digit registration; `path_up` works only when the preset travel matches the digit spacing.
- **Parallax depth** (Morph): move the background a short distance and the foreground a longer one; keep z-order identical on both pages or the tween jumps.
- **Click to reveal** (`trigger_shape`): place a visible question or control group and a separately grouped answer in non-overlapping areas on the same slide; bind the answer's `entrance_*` (and optional `after_effect` or companion target row) with `trigger: "on-click"` and `trigger_shape` set to the control's id (distinct from the animated target and free of hyperlinks).

---

## 5. Anchor Logic — Top-Level `<g id="...">`

Animations anchor on unique top-level `<g id>` content groups (`cover-title`, `card-1`). A single-effect group yields one Animation Pane row, `effects[]` several, each inheriting the slide Start unless it declares `trigger`; nested groups stay anonymous and untargeted.

**Hard rule — existing groups are not custom-animation intent**: during the custom stage derive one group per logical motion unit from claims, comparisons, sequence, causality, and narration — splitting coarse wrappers and merging fragments without changing appearance, never to hit a count — and run `list-groups` only after that rewrite.

**Chrome stays static by default**: a `data-pptx-layer` group is structural and never animates, and a full-canvas background rect becomes the slide background, which cannot animate either. Hidden groups (`display="none"` / `visibility="hidden"` / zero opacity) are not exported and cannot animate; groups carrying a hyperlink cannot serve as a `trigger_shape` source (`list-groups` labels every non-ordinary bucket). A static role/placeholder marker or a chrome-name id (background, header/footer, decor, watermark, page number, nav, logo, or a bare `rule` / decorative-line `hairline-rule`; a content group such as `commit-rule` is not chrome) keeps a group out of automatic animation and the scaffold; a sidecar entry that names it animates it — a background field panning (§4.1), a cover band sliding in — judged per page, never by category. Wrap logical sections in `<g id>` ([`shared-standards-core.md`](./shared-standards-core.md) §4.3); a root with no top-level group falls back to a bounded primitive set ([`svg-pipeline.md`](../scripts/docs/svg-pipeline.md)).

---

## 6. Validation and Read-Back

Export rejects an unknown effect, mode, or trigger, invalid timing or order, a missing slide, group, or `trigger_shape`, and any structural-layer target, then reads every slide back and compares it with the request; nothing is downgraded or omitted. The complete rules, the reverse projection `pptx_to_svg.py` writes into `animations.json`, and what read-back does not prove (final-video audio) are [`pptx-animations.md`](../scripts/docs/pptx-animations.md) §6 and [`pptx-transitions.md`](../scripts/docs/pptx-transitions.md) §6.

---

## 7. Video Adaptation Contract

Video renderers consume the resolved conversion trace through `video_motion_plan.py` ([`video-motion-plan.md`](../scripts/docs/video-motion-plan.md)), never a raw sidecar; the plan locks identity, order, effect, direction, and timing.

## 8. Limitations

- Generated animation belongs to the native PPTX built from `svg_output/`; `svg_final/` is static and inserting it creates no anchors.
- PowerPoint OOXML is the compatibility target; other apps may reinterpret behavior trees.
- PowerPoint's MP4 encoder may drop transition and object sounds, so sound-enabled MP4 uses the post-export mix or the capture contract.
- Direct-PPTX routes preserve unknown transition `AlternateContent` and keep Choice/Fallback advance attributes synchronized.

## 9. Implementation References

[`pptx_transitions.py`](../scripts/pptx_transitions.py), [`svg-pipeline.md`](../scripts/docs/svg-pipeline.md), [`pptx-transitions.md`](../scripts/docs/pptx-transitions.md), [`pptx-animations.md`](../scripts/docs/pptx-animations.md), [`video-motion-plan.md`](../scripts/docs/video-motion-plan.md).
