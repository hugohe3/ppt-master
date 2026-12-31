# Page Transitions & Per-Element Animations

Execution contract for generated-PPTX **page transitions** and **per-element object animations**, including deterministic Morph pairing: defaults, sidecar semantics, anchor selection, validation, and package read-back.

## Capability Menu — Open Here

Page authoring establishes the two slide states for Morph and the groups that can animate independently ([`executor-base.md`](./executor-base.md) §1.3).

| What the deck needs | Reach for | Decided at |
|---|---|---|
| A generic deck-wide entrance build | `-a auto` uses entrance presets; the default `after-previous` Start uses fixed `--animation-stagger` timing, not narration cues | Export; §2, §4 |
| An object changes role within a page | Keep independently changing units and any separate click source addressable while drawing; an `animations.json` sidecar binds enter, emphasize, move, exit, order, and timing | Page authoring, then §2, §4, [`customize-animations`](../workflows/stages/customize-animations.md) |
| Object reveals synchronized to recorded narration | Narration-cue sync derives `narration_animations.json` from `animations.json`, page-local SRT, and `narration_timing.json`; `-a auto` alone does not | Audio stage; [`generate-audio`](../workflows/stages/generate-audio.md) |
| A continuous action — slide-in, flip, camera push-in, progressive reveal, camera pan | **Morph: author the action as two static pages**, then select Morph and add explicit pairs when identity must be deterministic; the difference between two editable slides *is* the animation | **Page authoring, then motion post-processing** — §2.1, §3.1 |
| Ambient motion behind a fixed foreground | Group the moving image or atmosphere layer and frame both ends of the preset `path_*` travel | Page authoring, then §4.1 |
| Carousel, counting numerals, parallax depth, click-to-reveal | §4.2 illustrates recurring combinations of page states, paths, and shape triggers | Page authoring and motion pass |
| Unattended looping playback | `--auto-advance <seconds>`, optionally with `-t none`; add `--kiosk` when the show must loop and ignore clicks (signage, a touch guide navigated by its own buttons) | Export; §3 |
| A transition or object animation needs an audible cue | Optional `transition.sound` or object `sound`, selected after visual motion is final and synced from the global library; narrated MP4 uses either verified native mix or explicit capture, never both | Post-motion; §2.2 |
| Dense reading/discussion deck (boardroom, consulting, financial/policy review) | Transition-only (`-a none`) for immediate scanning | Export; §1 |
| Nothing should move | `--no-animations` | Export, §2 |

**Hard rule — Morph geometry precedes pairing**. Author both states and compatible direct-root group IDs even for static delivery; declare pairs in `animations.json` (§2.1), as `-t morph` relies on PowerPoint heuristics.

Match motion to each page's communication job; dense reading/discussion decks default to transition-only unless staged reveals are requested.

---

## 1. CLI Defaults

| Layer | Default | Why |
|---|---|---|
| Page transition | CLI `fade`, 0.4s | Calm baseline |
| Per-element animation | **`none` (off)** | A page appears as a whole; opt in with `-a auto` or one explicit `entrance_*` / `emphasis_*` / `path_*` / `exit_*` key |
| Sound effects | **`none` (off)** | No global sound is copied and no `<project>/sounds/` exists until a resolved cue selects one |

To regenerate with different settings, rerun the final checker when its report is absent or stale, then rerun `svg_to_pptx.py` on the same `svg_output/`; the authoring LLM reruns only for SVG repair. `-s final` is diagnostic only.

---

## 2. Custom Object-Level Animation

`-a auto` enables generic deck-wide entrances without a config. For a specific lifecycle (enter, move, emphasize, exit), `animations.json` controls playback and the SVG supplies every visible state.

**When the custom stage runs**: see [`customize-animations`](../workflows/stages/customize-animations.md) (When to Run); a §IX `Motion suggestion` informs an active pass but never triggers it.

Use final top-level IDs (§5). Export reads `<project>/animations.json` automatically.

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
| Inheritance | Unlisted slides and omitted fields inherit `defaults` and then the CLI |
| `--animation none` | Disables all per-element animation |
| `--no-animations` | Suppresses transitions and object motion. Generate still reads `animations.json` for `auto_advance`. Malformed JSON blocks export |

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
| Pair key | Use unique direct-root `<g>` IDs without `!!`. Export names both objects `!!<key>` in the Selection Pane |
| Eligible endpoints | Pair Slide-local groups. Exclude root primitives, native charts and tables (`graphicFrame`) and structured `data-pptx-placeholder` slots |
| Destination effect | A destination with pairs sets `effect: morph` explicitly (`morph_by` omitted or `object`; `word`/`character` rejected; a CLI override that changes the effect fails) |
| Chains | A middle slide may continue an object into another Morph under the same key |
| Uniqueness | One key never names two objects on a slide; one object never carries two keys; every `!!` key shared by adjacent Morph pages must be declared |
| Coexistence | Pairing coexists with in-slide animation and survives `-a none`. `--no-animations` suppresses Morph |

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

**Registry**: PowerPoint's 48 canonical transition keys (`pptx_animations.py --list`; `--describe-transition <effect>` prints `effect_options`). `transition.sound` (a `.wav` synced under §2.2) may accompany `effect: none`. CLI flags (`svg_to_pptx.py --help`): `-t/--transition` (default `fade`; `none` keeps explicit auto-advance), `--transition-duration` (default `0.4`), `--auto-advance <sec>` (> page animation total; click still advances), `--kiosk` (loop until Escape, ignore click/keys; only timings and hyperlinks advance). Invalid effects, options, or durations fail export with no silent downgrade ([`pptx-transitions.md`](../scripts/docs/pptx-transitions.md)).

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

**Hard rule — match object kind and topology**. Pair shape↔shape, picture↔picture or similarly structured group↔group (§2.1). IDs and geometry may differ. A shape paired with a picture or multi-child group cross-fades. Exclude `data-pptx-replace-with="chart"` or `"table"` containers.

**Single-slide arrival** — For a picture flying in from an edge, draw its group once at the landing position and bind `entrance_fly` (§4). Its `direction` names the origin side. Use `left` to enter from the left. Keep its caption with it or reveal it after landing.

**Off-canvas staging** — For a continuous handoff, place the incoming picture wholly beyond the source slide and at its destination on the next slide. Reverse those states for a departing picture. For a scrolling strip, translate all windows by the same distance, keeping their crops and spacing. To slide text through the frame, stage incoming copy below the canvas and outgoing copy above.

Mark wholly off-canvas endpoints per [`shared-standards-core.md`](./shared-standards-core.md) §4.3. A transparent `<a>` hyperlink may wrap the root group. When Morph is active, pair every staging endpoint in the destination’s `morph.pairs` (§2.1). Let Morph carry the arrival without a second entrance on that picture. Reserve `data-pptx-shape-name` for imports.

**Not supported**: Slide Zoom / Summary Zoom (use `trigger_shape` for same-slide click reveals and `#slide-N` hyperlinks for cross-slide navigation) and 3D — perspective, extrusion, and shear fail closed ([`svg-effects.md`](./svg-effects.md) §6.8); build the impression with offset, scale, overlap, and per-facet lightness.

---

## 4. Per-Element Animations

**CLI** — Enable deck-wide builds with `-a auto` or a canonical key such as `--animation entrance_fade`. Defaults are `--animation-duration` 0.4s and `--animation-stagger` 0.2s (`after-previous` only). Select a sidecar with `--animation-config <file>`. See `svg_to_pptx.py --help`.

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

**Registry**: **203 native object presets** — `entrance_*`, `emphasis_*`, `path_*`, `exit_*` (`pptx_animations.py --list` prints the categorized keys; `--describe <effect>` prints required/optional `effect_options`, e.g. `emphasis_change_font` requires `font_name`). Modes (`auto`, `mixed`, `random`) supply generic entrances only and never select emphasis, path, or exit. Full flags, grammar, and narration interactions: [`pptx-animations.md`](../scripts/docs/pptx-animations.md) §3, §8.

| Start (`--animation-trigger`) | Behavior |
|---|---|
| `on-click` | Presenter advances the main sequence (use when click-paced reveals are requested); forbidden with `--recorded-narration` |
| `with-previous` | One coordinated beat (for simultaneous cues or readable sibling waves via `delay`); stagger ignored |
| `after-previous` | Default click-free cascade between sequential beats with `--animation-stagger` |

A shared Start rhythm supports continuity across a slide (mix freely for simultaneous or presenter-controlled beats). Row-specific `trigger_shape` uses PowerPoint's separate Trigger → On Click of.

### 4.1 Slow ambient motion — the page that breathes

**Reference — ambient motion** — Put moving pictures in named playback groups. Mark static backgrounds per [`semantic-svg.md`](./semantic-svg.md) §4. A slow `with-previous` `path_left` / `path_right` moves imagery beneath fixed text, scrims and cuts (`#M1-07`, `#M1-10`, `#P1-09`). Match overscan to preset travel (e.g. `0.25` canvas width) for full bleed at both ends. Use Morph for exact registration.

### 4.2 Recurring recipes

- **Carousel** (Morph, §2.1/§3.1): hold a fixed row of card frames and rotate content through them one position per page, pairing each moving content unit; frames stay static and unpaired.
- **Odometer** (Morph or path): shift a vertical 0–9 strip behind a stationary window (`#M1-08`). Pair aligned states with Morph for exact digit registration; `path_up` works only when the preset travel matches the digit spacing.
- **Parallax depth** (Morph): move the background a short distance and the foreground a longer one; keep z-order identical on both pages or the tween jumps.
- **Click to reveal** (`trigger_shape`): place a visible question or control group and a separately grouped answer in non-overlapping areas on the same slide; bind the answer's `entrance_*` (and optional `after_effect` or companion target row) with `trigger: "on-click"` and `trigger_shape` set to the control's id (distinct from the animated target and free of hyperlinks).

---

## 5. Anchor Logic — Top-Level `<g id="...">`

Animations anchor on unique top-level `<g id>` content groups (`cover-title`, `card-1`). A single-effect group yields one Animation Pane row, `effects[]` several, each inheriting the slide Start unless it declares `trigger`; nested groups stay anonymous and untargeted.

For first-pass units follow [`shared-standards-core.md`](./shared-standards-core.md) §4.3. For candidate planning and local repairs follow [`customize-animations`](../workflows/stages/customize-animations.md) §2.

**Static layers** — Structural `data-pptx-layer` groups and promoted full-canvas background rectangles cannot animate. Hidden groups (`display="none"`, `visibility="hidden"` or zero opacity) do not export. Hyperlinked groups cannot serve as `trigger_shape` sources.

**Chrome** — Explicit static role/placeholder markers (`group(role=...)` / `data-pptx-role`) reliably exclude chrome from automatic motion and scaffolding even when referenced as a `trigger_shape` control. Marker-free chrome IDs follow a name heuristic (a `*-header`/`*-footer` group reaching the page's median font size stays a title/content target). Name eligible groups explicitly in the sidecar for intentional effects such as background pans (§4.1). Check `list-groups` for classifications including background, header/footer, decor, watermark, page number, nav, logo, `rule` and `hairline-rule` (`commit-rule` remains content).

**Fallback** — Without a top-level group, automatic animation can target up to 8 eligible root primitives. More than 8 disables fallback.

---

## 6. Video Adaptation & Limitations

Native PPTX export supports all **203 object animations and 48 transitions** (used directly by PowerPoint's native MP4 export or live slideshow capture per [`video-design.md`](./video-design.md)). Separately, external SVG-native video renderers consume the resolved conversion trace through the auxiliary `video_motion_plan.py` adapter ([`video-motion-plan.md`](../scripts/docs/video-motion-plan.md)), never a raw sidecar; that auxiliary planner currently maps **22 entrance keys and 5 canonical transitions** (unmapped object effects and remaining transitions degrade with `source_effect_supported=false` / `adaptive_crossfade`). Validation, read-back, and reverse import rules live in [`pptx-animations.md`](../scripts/docs/pptx-animations.md) §6 and [`pptx-transitions.md`](../scripts/docs/pptx-transitions.md) §6.

- Generated animation belongs to the native PPTX built from `svg_output/`; `svg_final/` is static and inserting it creates no anchors.
- PowerPoint OOXML is the compatibility target; other apps may reinterpret behavior trees.
- PowerPoint's MP4 encoder may drop transition and object sounds, so sound-enabled MP4 uses the post-export mix or the capture contract.
