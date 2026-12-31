# Confirm UI — Strategist and Template Confirmation Page

> The interactive surface for [Guided Mode](../../workflows/generate-pptx.md)
> Step 4. Stage 1 shows the communication recommendation
> and the template/free-design choice on one page and confirms both with one
> submission. That submission writes the Strategist contract to `result.json`
> and the selection sidecar to `template_selection.json`. The agent then installs
> any selected workspace; the server verifies its `template_install.json` before
> exposing Stage 2. Users can confirm all defaults or set individual constraints
> and delivery options. Chat confirmation follows the same order without
> creating UI receipts.

## Authority and Scope

| Concern | Owner |
|---|---|
| Stage-1 combined confirmation and post-confirmation installation order | [`generate-pptx.md`](../../workflows/generate-pptx.md) |
| Template option/selection schema and page transport | This document |
| Step 4 gate and pipeline order | [`generate-pptx.md`](../../workflows/generate-pptx.md) |
| Confirm UI schema | This document |
| Stage 1 / final Stage 2 field membership | This document |
| Server launch / wait / shutdown behavior | This document |
| Port and lock behavior | This document |
| Chat fallback equivalence | This document |
| Confirmed-value precedence | [`generate-pptx.md`](../../workflows/generate-pptx.md) plus this document's `result.json` contract |

**Hard rule**: Keep detailed Confirm UI behavior here. The Generate route may summarize orchestration, but it should not duplicate the full JSON schema, catalog behavior, or launcher lifecycle.

**Model-facing procedure lives elsewhere**: the surface decision, chat/delegated listing, always-on Stage-1 chat handoff, in-run UI → chat switch, and the authoring shapes of `recommendations.stage1.json`, `recommendations.stage2.json`, and `result.json` are owned by [`confirm-surface.md`](../../references/confirm-surface.md), which the Strategist reads. This document keeps the server lifecycle, the template-selection sidecar, catalogs, the progression guard, and the complete field semantics that the server validates.

## `confirm_ui/server.py`

The following launch and wait commands belong to the **UI branch only**:

```bash
python3 scripts/confirm_ui/server.py <project_path> --daemon         # launch combined Stage 1
python3 scripts/confirm_ui/server.py <project_path> --wait-only --wait-stage stage1  # communication + template selection
python3 scripts/confirm_ui/server.py <project_path> --wait-only       # current final Stage 2
python3 scripts/confirm_ui/server.py <project_path> --daemon --port 5051
python3 scripts/confirm_ui/server.py <project_path> --no-browser
python3 scripts/confirm_ui/server.py <project_path> --timeout 0   # disable idle auto-shutdown
python3 scripts/confirm_ui/server.py <project_path> --shutdown    # Step 4 cleanup (idempotent)
```

- Without `--port`, binds the first free port from `127.0.0.1:5050`; the launch log prints the actual URL. `--port N` is exact and fails when unavailable. Auto-open is suppressed by `--no-browser`.
- In `--daemon` mode the launcher starts the child with browser opening suppressed, then accepts readiness only when `GET /api/health` identifies this confirm service, project, and child process. It opens the printed `http://127.0.0.1:<port>` URL only after that check.
- Confirm UI and live preview use different defaults (`5050` / `6060`) and separate project-local locks (`.confirm_ui.lock` / `live_preview/lock.json`). Step 4 shuts down the confirm service before ending; concurrent projects may use different ports.
- `--daemon` starts the Flask process in the background and returns after the health check. Every Guided Mode UI run launches directly into combined Stage 1 and keeps the same process live through final Stage 2. The wait budget defaults to **590 s** (`--wait-timeout`); timeout stops only the waiter (it does not shut the server down), and the caller re-checks both Stage-1 receipts before chat fallback.
- **Foreground mode (managed hosts / Windows Job sandboxes)**: omitting `--daemon` runs Flask in the foreground with the same port, lock, and `--no-browser` / `--timeout` behavior. On Windows hosts that forbid Job breakaway and tear down per-command Jobs when a command exits, `--daemon` logs a breakaway warning and the child cannot outlive the launcher; start the foreground command as a host-managed background task instead, verify `GET /api/health` from a separate call, and continue using `--wait-only` and `--shutdown` as usual.
- `--wait-only` attaches to the page opened by `--daemon` and blocks until the requested receipt. If it is already persisted, the command returns before recovery, so a fast submit between launch, chat handoff, and wait is not lost. Otherwise, if the recorded server died, it restarts on the recorded/default port. Use `stage1` for the combined communication/template submission and the default/final wait for Stage 2.
- Stage 2 checks the selected roots and the installer's receipt directly. There is no manual completion command or handoff sidecar.
- `--shutdown` stops a confirm server left running for this project and exits — **idempotent** (a no-op when nothing is running). Tries a graceful `/api/shutdown`, falls back to killing the recorded pid, then clears the lock. Generate Step 4 runs this on every path so the selected port is released before live preview starts.
- A run starts with `recommendations.stage1.json` containing `template_options`. The complete recommendation's canonical JSON SHA-256 participates in the option digest. Changing its content starts a new round and invalidates old selections, results, installation receipts and Stage-2 recommendations. To deliberately repeat identical choices in a new round, change a top-level `revision` value; touching timestamps or reformatting JSON does not start a round. Legacy standalone options/handoff files are ignored. Old results without the content binding require Stage 1 again.
- Per-project lock at `<project_path>/.confirm_ui.lock` — duplicate launches are refused; stale locks (dead pid) are overwritten.
- Idle auto-shutdown after 900 s by default; `/api/shutdown` exits gracefully and releases the lock.
- Stage-1 `GET /api/recommendations` embeds the server-built candidate catalog
  as top-level `template_options`. Its `/api/confirm` submission validates
  the rendered options digest and current candidate keys, then writes `template_selection.json` beside the pure
  Strategist `result.json`; there is no independent template-options endpoint,
  template-confirm endpoint, or template wait stage. The same APIs later serve
  Stage 2 and strip legacy `template_reuse_scope` / `template_adherence`
  fields. The completed template handoff is authoritative: `free_design`
  strips a stray `template_application`, while `templates` exposes that
  editable natural-language field in Stage 2.

Dependency:

```bash
pip install flask
```

## Stage-1 template-selection sidecar contract

Template selection shares the Stage-1 page and submit action but remains a
separate artifact from the Strategist contract. Its files live under
`<project_path>/confirm_ui/`; selection keys never enter `result.json`.

### Input — `recommendations.stage1.json.template_options`

```json
{
  "stage": "stage1",
  "primary_language": "en",
  "revision": 1,
  "template_options": {
    "schema_version": 1,
    "phase": "template",
    "lang": "en",
    "default_mode": "templates",
    "explicit_workspace_roots": ["/absolute/path/to/template-workspace"]
  }
}
```

- `schema_version` is exactly `1`; `phase` is exactly `template`.
- `lang` is optional, but when present it is a non-empty UI-language string.
- `default_mode` is required and is exactly `free_design` or `templates`.
  Ordinary requests use `free_design`; explicit template intent or any supplied
  exact root uses `templates`. It initializes the UI but never locks the user.
- `explicit_workspace_roots` is required even when empty. Every item is a
  unique absolute path resolving to an existing directory with a library
  `templates/design_spec.md`, one or more project-qualified
  `templates/design_spec.<kind>.<id>.md`, or compatible legacy
  `design_spec.md`.
- The array supplies exact-root candidates. The user may select multiple roots
  when their kind sets do not overlap; each root is selected atomically.
- Do not write library entries into this block. The server reads the four
  `templates/{brands,styles,layouts,decks}/*_index.json` files and any existing
  `templates/local/{brands,styles,layouts,decks}/*_index.json`, merges each kind's
  built-in and local candidates, derives each direct-child workspace root,
  and validates that it exists with `templates/design_spec.md`. It never scans
  kind directories.

Stage-1 `GET /api/recommendations` embeds this browser catalog as top-level
`template_options`:

```json
{
  "schema_version": 1,
  "phase": "template",
  "lang": "zh",
  "default_mode": "free_design",
  "library": {
    "brand": [],
    "style": [],
    "layout": [],
    "deck": []
  },
  "explicit": [],
  "preselected_keys": [],
  "options_sha256": "<64 lowercase hex characters>"
}
```

A library candidate has `key`, `source: "library"`, `kind`, `id`, `label`,
`summary`, and canonical absolute `workspace_root`. Built-in keys use
`library:<kind>:<id>`; local keys use `library:local:<kind>:<id>`. If both layers
contain the same ID, both remain selectable with `built-in` / `local` labels.
IDs share `register_template.py`'s Unicode-aware validation, including Chinese
names; invalid index entries stop catalog loading. An unregistered explicit
candidate has `key`, `source: "explicit"`, parsed `kind`, `label`, and
canonical absolute `workspace_root`. If a supplied root exactly equals a registered canonical
root, the server reuses the library candidate/key instead of duplicating it as
explicit. Candidate keys are server-owned. The Stage-1 submit payload carries
the current `{ "mode": "free_design"|"templates", "selection_keys": [...] }`
beside the Strategist fields; the server validates that selection and writes it
to the sidecar rather than copying keys into `result.json`.

When the input supplies exactly one root, `preselected_keys` contains its
resolved candidate key as a convenience default, including when exact equality
reclassifies it as library. When several roots are supplied, all remain
candidates but none is preselected; supplying paths does not select all of them.

**Page selection model**: Stage 1 first asks the user to choose `Free design` or
`Use templates`, initialized from `default_mode` but always switchable. Exactly
one supplied root may initialize its candidate as an editable convenience
default; multiple roots remain unselected. Only `Use templates` expands the
candidate controls: Brand, Style, Layout, and Deck each have one registered
single-select dropdown, and Specified has one checkbox per exact root with its
path and kinds visible. Every dropdown includes `None`; template mode cannot submit until at
least one root is selected. Free design clears all selections. Registered kinds may
be combined, and the complete selection contains at most one contribution per
kind. Layout and Deck may coexist; Layout takes structural precedence. Each specified
root contributes every kind it exposes and may coexist with other explicit or
registered roots of non-overlapping kinds. Conflicts block submission; path order
and source provenance never grant priority.

### Output — `template_selection.json` (written with Stage 1)

```json
{
  "schema_version": 1,
  "phase": "template",
  "status": "confirmed",
  "mode": "templates",
  "selections": [
    {
      "source": "library",
      "kind": "style",
      "id": "example_style",
      "workspace_root": "/canonical/library/root/example_style"
    },
    {
      "source": "explicit",
      "kind": "deck",
      "workspace_root": "/canonical/unregistered/workspace/root"
    }
  ],
  "root_snapshots": [
    {
      "workspace_root": "/canonical/library/root/example_style",
      "source": "library",
      "kinds": ["style"],
      "specs": [{"kind": "style", "id": "example_style", "path": "templates/design_spec.md"}],
      "files": {"templates/design_spec.md": "<source SHA-256>"}
    },
    {
      "workspace_root": "/canonical/unregistered/workspace/root",
      "source": "explicit",
      "kinds": ["deck"],
      "specs": [{"kind": "deck", "id": "example_deck", "path": "templates/design_spec.deck.example_deck.md"}],
      "files": {"templates/design_spec.deck.example_deck.md": "<source SHA-256>", "templates/01_cover.svg": "<source SHA-256>"}
    }
  ],
  "options_sha256": "<64 lowercase hex characters>",
  "selection_sha256": "<64 lowercase hex characters>",
  "confirmed_at": "2026-08-04T12:00:00"
}
```

`mode: "free_design"` requires `selections: []`; `mode: "templates"` requires
at least one selection. Roots are unique canonical absolute paths. A library
selection contains exactly `source`, `kind`, `id`, and `workspace_root`; an
explicit selection contains exactly `source`, `kind`, and `workspace_root`.
Multiple explicit workspace roots may coexist. The unit of choice is
the root: the browser's specified-path control lists roots, and
selecting one emits a selection for every kind that root exposes. Across those
emitted selections and all library choices, each kind appears at most once.
Layout and Deck may coexist; downstream installation gives Layout structural
precedence. The browser cannot submit arbitrary paths
because the server resolves posted keys against the catalog it just built.
`root_snapshots` freezes each selected root's source label, kinds, spec identities,
and SHA-256 hashes for all files under `templates/`, `images/`, and `icons/`.
`options_sha256` binds the receipt to the entire Stage-1 recommendation, built-in
indexes, non-empty local indexes, and
resolved candidates. `selection_sha256` binds the mode, canonical sorted
selections, and snapshots to that option hash. Every receipt read checks source
bytes and rebuilds the catalog using the frozen selected-root kinds, while
retaining option/index and unselected-candidate drift checks. A changed in-place
project root is accepted only when a matching installer receipt proves the
expected installed specs, active roster, and required assets. External source
changes still require confirmation again. Old selections without snapshots must
be confirmed again; the server does not reconstruct historical authorization.

The Stage-1 submission writes this receipt and the Stage-1 `result.json`
together. Generate reads both exactly once after `--wait-only --wait-stage
stage1` returns. Free design skips installation. Template mode runs
`apply-template-workspace` against all selected roots and waits for complete
project-local installation, which the server checks directly. Installation validates and maps each distinct root once while
preserving its separate specs; Stage 2 resolves segment ownership and
current-project fit from the installed set. Strategist never reads the source
roots.

### Installation and Stage-2 readiness

Stage 2 reads the current selection and the machine receipt from
[apply_template.py](template-tools.md#apply_templatepy). The receipt's roots,
kinds, selection digest, complete installed spec set, active roster and required
file hashes must match. Missing, unrelated or modified installation blocks both
GET recommendations and POST confirmation. Additional project images/icons are
allowed; free design requires no installation receipt.

Write top-level `selection_sha256` in `recommendations.stage2.json`, copied from
the current `template_selection.json`. The server also binds `result.json` to
the complete Stage-1 input (`stage1_sha256`) and the user selection
(`selection_sha256`). No readiness decision depends on cross-file timestamps.
Stage-1 POST includes top-level `options_sha256` from the catalog the browser
rendered; a stale page must reload before confirming. The browser performs this
transport step automatically.

`--complete-template-selection` and `--reset-template-selection` were removed.
Keep the confirmed Stage-1 file unchanged while authoring Stage 2. A new
Stage-1 content revision starts another round without deleting any prior files;
old files cannot authorize Stage 2 for that new input.

## Round-trip data contract

The server derives the active stage from the two recommendation files and the
receipts under `<project_path>/confirm_ui/`. Each file has a top-level `stage`.
`GET /api/session` reports `ready_user`, `waiting_agent`, `error` or `done`.
`GET /api/recommendations` serves the current stage with `Cache-Control: no-store`.
`POST /api/confirm` checks the declared stage, predecessor and the bindings above
before writing any receipt.

| Input | Browser submits | Result | Next action |
| --- | --- | --- | --- |
| `recommendations.stage1.json` | `stage1`, `options_sha256`, template keys and current answers | `stage1`, `stage1-confirmed` plus the selection sidecar | Keep the page open while the agent installs selected templates and prepares Stage 2. |
| `recommendations.stage2.json` | `final`, the current `selection_sha256`, constraints and production choices | `final`, `confirmed` | The browser requests shutdown after a successful write. |

The browser polls while waiting for Stage 2. Reloading a ready Stage 2 restores
the confirmed Stage-1 contract. Unsubmitted Stage-2 edits are browser-local.
An unchanged completed round remains closed.

### Input — `recommendations.stage1.json` (includes template options)

```json
{
  "stage": "stage1",
  "lang": "en",
  "primary_language": "en-US",
  "recommend": { "canvas": "ppt169" },
  "audience": { "value": "Product leads" },
  "communication_intent": { "value": "" },
  "audience_outcome": { "value": "" },
  "core_message": { "value": "" },
  "delivery_context": { "value": "" },
  "artifact_afterlife": { "value": "" },
  "content_divergence": { "value": "" },
  "reference_doc": { "value": "" },
  "template_options": {
    "schema_version": 1,
    "phase": "template",
    "default_mode": "free_design",
    "explicit_workspace_roots": []
  }
}
```

The seven communication fields accept free text. They preserve the exact
submitted strings, including cleared values. A profile can set
`{"value": "...", "locked": true}` to keep a field read-only. For example,
Beautify can lock `content_divergence` to preserve wording and page structure.

`recommend.canvas`, top-level `canvas.value` locks and submitted `canvas` values
accept the empty string (Unrestricted), a registered ID, an alias or an integer
width × height. Each side must be 96–5376 px. Use `x`, `X` or `×` between the
numbers. The browser and server resolve aliases first, so `16x10` selects
`ppt1610`. New receipts store preset IDs or sizes such as `960x1280`.
Invalid values leave the previous receipt intact. The server reads older
receipts without rewriting them. A confirmed Stage 1 canvas, including a
cleared choice, supersedes any duplicate Stage 2 recommendation or lock.

Non-empty `primary_language` values
are normalized to BCP-47. The server accepts supported legacy aliases and
rejects ambiguous tags such as `und` and bare `zh`. A blank leaves the
content language open for the Strategist. The UI language `lang` is separate.

`reference_doc.value` is optional and defaults to `""`. The user may enter a
local Markdown file, a `design_spec.md` or brand guidelines. The server trims
the path and stores it as a string. The Strategist resolves and reads the
document after Stage 1. Neither the browser nor the server checks that path
or treats it as a template workspace. Stage 2 shows the confirmed path as
read-only and the final receipt retains it even when a client omits it.

### Input — `recommendations.stage2.json`

For free design, this minimal input enables a single-click confirmation.

```json
{
  "stage": "stage2",
  "selection_sha256": "<copy from template_selection.json>"
}
```

The server supplies omitted defaults in memory. An explicit version of the
same settings follows.

```json
{
  "stage": "stage2",
  "selection_sha256": "<copy from template_selection.json>",
  "recommend": {
    "delivery_purpose": "unrestricted",
    "image_usage": ["unrestricted"],
    "image_ai_path": "auto"
  },
  "page_count": { "value": "unrestricted" },
  "custom_requirements": { "value": "" },
  "image_notes": { "value": "" },
  "outline_mode": { "value": "unrestricted" },
  "design_spec_depth": { "value": "brief" },
  "refine_spec": { "value": false },
  "proactive_speaker_notes": { "value": true },
  "proactive_custom_animations": { "value": true },
  "proactive_narration_audio": { "value": false }
}
```

For `templates`, also supply `template_application.value` as one editable
paragraph describing how to apply the installed prototypes. Use exact SVG
basenames for prototype-specific instructions. The final string goes to
**Template Application** in Design Spec §I. Free design strips this field.
Internal `template_reuse_scope`, `template_adherence` and retired
`formula_policy` controls stay out of the receipt.

## Field shapes

### Optional content suggestions

Stage 2 accepts a top-level `suggestions` object. Each key is optional.
Hints never prefill a control, change a lock or enter `result.json`.
Choosing one uses the same result shape as a manual selection. With no
constraints, confirming immediately keeps all nine fields unrestricted.

| Key in `suggestions` | Accepted value |
| --- | --- |
| `color` | Up to three objects with a `palette` containing all six HEX roles listed under Visual constraints. |
| `typography` | Up to three pairs of `title_font` and `body_font`. Optional `title_english` and `body_english` each name one English face. Optional `body_size` and individual `sizes.title`, `sizes.subtitle`, `sizes.annotation` are positive pixel numbers. |
| `visual_style`, `image_strategy`, `mode`, `icons` | Up to three IDs per picker from its own catalog. Both `"blueprint"` and `{"id":"blueprint","note":"Technical diagrams"}` become ID objects in the API. Use rendering IDs for `image_strategy`. |
| `page_count`, `delivery_purpose`, `image_usage` | One value per control using the common constraints below, e.g. `"10-12"`, `"balanced"`, `["provided","web"]`. Integer page counts become strings. |

Palette and font cards accept optional `name` and `note` strings. The server
checks preset IDs by filename without reading the preset documents.

On non-English decks, a single suggested family updates only `primary`.
The editor splits a bilingual stack in either order using catalog language
metadata. An explicit English face takes precedence over the stack.

### Common constraints

| Field | Input and result |
| --- | --- |
| `custom_requirements` | A top-level `{ "value": "" }` accepts instructions and exclusions. The trimmed result string becomes a restriction when non-empty. |
| `page_count` | Missing, blank or `unrestricted` resolves to `unrestricted`. A positive integer or an ordered inclusive range such as `"12-15"` sets a limit. Planned outlines resolve the range to an exact roster in §IX. |
| `delivery_purpose` | `unrestricted` leaves reading mode open with a balanced sizing baseline. Explicit `presentation`, `balanced` or `text` selects presenter-led, shared or self-contained reading respectively. |
| `image_usage` | A non-empty array of distinct source IDs. `["unrestricted"]` allows a subject-specific mix of source material, web images, generated images and maps. `["none"]` disallows images. Each of these two choices must stand alone. |
| `image_ai_path` | `auto`, `api`, `host-native` or `manual`. Available under advanced image settings for unrestricted sources, expanded when `ai` is selected. Defaults to `auto`. An active AI choice requires a submitted or prefilled path. Other concrete selections omit it. |
| `image_notes` | Optional prose for required assets, page roles and exclusions. The browser omits blank notes. |

Specific sources can combine `provided`, `web`, `ai` and `placeholder`.
`provided` includes project-local deterministic assets such as `geo_map.py`
basemaps when noted. The set limits eligible sources. Only explicit
instructions require a given asset or source. A legacy single ID is accepted
and saved as an array.

### Visual constraints

All six controls default to **Unrestricted**. Browsing previews and changing
the interface language leave selections unchanged. Choosing a value restricts
that field alone. Returning it to **Unrestricted** clears only that field.
A top-level field with `locked: true` and a complete `value` stays fixed.
Locked custom mode or visual style also requires its locked behavior field.

- **Color** accepts a six-role `color.palette` or
  `{"name":"custom","custom":"Warm white with a navy accent"}`.
  The palette uses `background`, `secondary_bg`, `primary`, `accent`,
  `secondary_accent` and `body_text` (legacy `text` accepted). The editor
  previews the current HEX values inline.
- **Typography** offers language-filtered Office fonts and installed font
  names. Both `heading` and `body` carry `primary` and `css`, plus `english`
  for non-English decks. Legacy `cjk` and `latin` aliases remain readable.
  `body_size` and `sizes.title`, `sizes.subtitle`, `sizes.annotation` are
  positive pixel values. See [canvas formats](../../references/canvas-formats.md)
  for baseline sizing. Reading-mode changes update only unpinned sizes.
  Point equivalents and out-of-range reminders are advisory.
- **Icons** previews libraries via `/api/icon-previews` and selects one
  library, emoji or `none`. Content-driven brand marks stay outside this control.

| Picker | Preset example in the final payload | Required prose for `custom` |
| --- | --- | --- |
| Visual style | `"visual_style":"swiss-minimal"` | `visual_style_behavior` |
| Image style | `"image_strategy":{"rendering":"sketch-notes"}` | `image_strategy.behavior` |
| Narrative mode | `"mode":"pyramid"` | `mode_behavior` |

Image style applies only to AI-generated visuals. It leaves `image_usage`
unchanged, stays available with unrestricted sources or `ai`, and is disabled
for `none`. With other sources, the selection stays dormant until AI is enabled.

The server trims IDs and validates each against the corresponding Markdown
filenames under `references/visual-styles/`, `references/image-renderings/` or
`references/modes/`. Unknown IDs, blank custom prose and top-level
`image_rendering` return HTTP 400. Use `image_strategy` in `restricted_fields`
and copy its `rendering` ID to **Image Rendering** in Design Spec §III.
The compiler writes `colors.image_rendering` independently of palette choices.

### Delivery and workflow

| `outline_mode` | `design_spec_depth` | Effect |
| --- | --- | --- |
| `unrestricted` | `brief` | Mutable `§IX (Reference)` working outline (slide count and per-slide pacing remain unlocked). |
| `planned` | `brief` | Short content blocks per slide. |
| `planned` | `complete` | Complete slide briefs with wording. |

Depth appears only for a planned outline. Spec review (`refine_spec`)
defaults to `false`; enabling `refine_spec: true` requires `planned` with
`complete` (legacy `generation_mode: "split"` payloads remain accepted with
the same requirement, though the retired control is omitted for new runs).
The UI enforces this dependency and the server rejects contradictions. To
require planning while leaving depth editable, set
`"outline_mode":{"value":"planned","locked":true}`.

Speaker notes and custom animations default on. Narration defaults off.
The receipt preserves all three booleans independently. If narration needs
notes, the Strategist records the effective dependency in the Design Spec.

### Compatibility with earlier sessions

Omit `design_directions` for new sessions. A missing candidate array or
`{"selected":"unrestricted","candidates":[]}` also starts unrestricted.
No color or typography candidates are required.

A non-empty legacy direction list still requires exactly three complete
candidates with unique IDs, names, custom mode and style behaviors, a
palette, typography, icons, and custom image rendering with name, visual,
mood and behavior. `selected` accepts `"unrestricted"` or an integer index
from 0 to 2. Omission with candidates selects index 0. A concrete selection
restricts all six visual fields. The supplied direction can be restored
after editing, and profile locks still apply. Legacy standalone palette and
font grids remain optional. Historical receipts without outline and depth
retain `planned` and `complete`.

## Catalogs — `static/catalogs.json` (the finite option universe)

The page loads `GET /api/catalogs`, falling back to `/static/catalogs.json`.
The server refreshes canvas IDs, `dim` and `viewbox` from `config.CANVAS_FORMATS`
and aliases from `project_utils.CANVAS_FORMAT_ALIASES`. The selector displays
five localized groups and the selected preset's `use_*` text. Print presets
also show scaling guidance. Switching languages preserves an open custom
input even when the field is still empty.
`fonts`, `palettes` and `modes` supply local editor choices. Grouped
`visual_styles` and `image_renderings` items carry `preview` URLs under
`/static/style_previews/` and `/static/rendering_previews/` respectively.
Localized fields use the suffixes `_zh`, `_zh_tw`, `_en` and `_ja`. The
language picker persists the user's choice over the suggested `lang`.
Legacy direction text also accepts unsuffixed prose.

### Output — `result.json` (written on submit, read by the AI)

The two field lists partition the six visual fields plus `page_count`,
`image_usage` and `delivery_purpose`. The server checks for duplicates,
overlap, missing names, contradictory concrete values and changes to locked
fields. Earlier six-field submissions are expanded before saving. Non-empty
`custom_requirements` joins the restricted list. Unrestricted visual keys
and their behavior fields are omitted. Common fields retain their explicit
unrestricted values.

Omitted common fields in a compact final submission inherit the Stage 2
values, including an active AI path. To release a prefilled constraint,
submit `unrestricted` for that choice or clear the text in `custom_requirements`.
Locked fields still follow the profile.

For example, after setting only a palette, a final receipt contains the
following values alongside the Stage-1 answers and production settings.

```json
{
  "stage": "final",
  "status": "confirmed",
  "stage1_sha256": "<server-bound Stage-1 digest>",
  "selection_sha256": "<current selection digest>",
  "reference_doc": "",
  "custom_requirements": "",
  "design_direction_mode": "unrestricted",
  "restricted_fields": ["color"],
  "unrestricted_fields": [
    "mode", "visual_style", "typography", "icons", "image_strategy",
    "page_count", "image_usage", "delivery_purpose"
  ],
  "color": {
    "name": "Coast",
    "palette": {
      "background": "#F7FAFF", "secondary_bg": "#E4EEFB",
      "primary": "#163E76", "accent": "#2575E4",
      "secondary_accent": "#29B6B9", "body_text": "#12263C"
    }
  },
  "page_count": "unrestricted",
  "image_usage": ["unrestricted"],
  "image_ai_path": "auto",
  "delivery_purpose": "unrestricted",
  "outline_mode": "unrestricted",
  "design_spec_depth": "brief",
  "refine_spec": false,
  "proactive_speaker_notes": true,
  "proactive_custom_animations": true,
  "proactive_narration_audio": false
}
```

After final confirmation, preserve the confirmed contract, reference
instructions, explicit limits and delivery choices in `design_spec.md`.
Run [`project_manager.py compile-lock`](project.md) after any review.
The compiled `spec_lock.md` selects Guided Mode in
[`project_manager.py quick-verify`](project.md#verify-a-quick-or-guided-mode-draft).
