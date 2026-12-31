# Project Tools

> **`import-sources`** moves only sources already under the repository's
> `projects/` tree. It copies every other local path, even when `--move` is supplied.
> Use `--copy` to preserve a projects-local source.

Project tools create, validate, and inspect the standard PPT Master workspace.

## `project_manager.py`

Main entry point for project setup and validation.

```bash
python3 scripts/project_manager.py init <project_name> [--quick-generate] [--format <registered_format>]
python3 scripts/project_manager.py import-sources <project_path> <sources...> [--move | --copy] [--no-image-propagation]
python3 scripts/project_manager.py inspect-reference <project_path> <ref> [ref ...] [--max-pages N | --pages LIST] [--skip-preview] [--json]
python3 scripts/project_manager.py adapt <parent_project> --to <registered_format> [--purpose <purpose>] [--dry-run] [--name <name>] [--dir <dir>] [--source <rel> ... | --all-sources] [--asset <rel> ... | --all-assets] [--icon <rel> ... | --all-icons] [--supplement <file> ...] --expect <digest> [--json]
python3 scripts/project_manager.py adapt-uses <child_project> --uses <json_or_-> [--json]
# Guided Mode after any requested review
python3 scripts/project_manager.py compile-lock <project_path> [--json]
python3 scripts/project_manager.py validate <project_path>
# Both modes after authoring
python3 scripts/project_manager.py quick-verify <project_path> [options]
python3 scripts/project_manager.py reconstruct-spec <project_path> [--output-dir <dir>] [--json]
python3 scripts/project_manager.py info <project_path>
python3 scripts/project_manager.py page-context <project_path> P07 [--pretty] [--record-usage]
python3 scripts/project_manager.py page-context-report <project_path>
```

Notes:

- Skip `import-sources` for chat-only content. SVG, EMF and WMF analysis uses
  intrinsic bounds first and the manifest display ratio only as a fallback.
- `import-sources --no-image-propagation` keeps extracted companion assets and
  their Markdown references in `sources/`, skipping their copy/manifest merge
  into the runtime `images/` pool. Create Template project-scope reference
  intake requires this switch. See
  [Create Template §1A](../../workflows/create-template.md#1a-pptx-reference-single-or-multiple).
  Generate keeps the default propagation. It covers
  new conversions and existing companion Markdown. Explicit image inputs
  still enter `images/`. Previously imported images remain in place.
- A moved topic-research pair `projects/<slug>.md` takes its sibling
  `projects/<slug>_web_sources/` along to `analysis/research_web_sources/`.
- Local sources under `projects/` are moved into the target project unless
  `--copy` is passed; a file inside another project's tree is copied unless
  `--move` is explicit, so borrowing a finished project's slices never empties it.
- Without `--dir`, `init` creates the project under the repository's
  `projects/` when run inside the repository checkout, and under
  `<working folder>/projects/` otherwise (skill-only installations).
- `--format` accepts a registered canvas ID or alias. Omit it for a custom canvas.
- Without `--format`, `init` creates `<name>_<YYYYMMDD>`; a name that already
  ends in `_<YYYYMMDD>` is used as-is (no second date). Authoring records the
  canvas in the first SVG for Quick Mode or the Design Spec and compiled
  `spec_lock.md` for Guided Mode.
- With `--format`, `init` preserves the registered form
  `<name>_<format>_<YYYYMMDD>` and normalizes aliases such as `xhs`.
  A supplied dated directory name stays intact.
- The `- Canvas format: <id>` line in `README.md` pins the canvas. The deferred
  marker preserves the entire topic before the date. Project info uses the
  Design Spec or first SVG when authoring determines the size. In a legacy
  workspace without a Design Spec it also recognizes the lock's canvas.
  Only infer a suffix when no explicit source is available. Match the longest
  registered ID or directory-safe alias. For example, a pinned `banner` in
  `brand_youtube_banner_20261231` keeps the export name `brand_youtube`.
- Quick Mode (default) uses `init --quick-generate` to create `svg_output/`
  and `validation/workflow.log` without a README.
- `import-sources` always copies files outside `projects/` into `sources/`.
- `--move` applies only to sources under the repository's `projects/` tree
- Supplied bitmaps and SVG/EMF/WMF files keep their original format in
  `sources/` and get collision-safe names in `images/`. Converter companions
  use `image_manifest.json` to propagate extracted assets. For an article
  without that manifest, pass both `article.md` and `article_files/`.
  EMF/WMF files can appear blank in a browser. See [native export](svg-pipeline.md).
- When a batch stages images, [the importer](../project_management/imported_images.py)
  atomically appends missing filenames to [`images/image_sources.json`](image.md#image_sourcesjson-format).
  It preserves existing records and metadata, matches filenames case-insensitively
  and rejects a damaged manifest. Each new `items` entry records the runtime
  filename, project-relative archived `source_path`, dimensions, `status: Existing`,
  `provider: provided`, `selection_method: imported-source` and `license_tier: manual`.
  No credit is inferred. Review rights before external use.
- The same batch runs [`analyze_images.py`](../analyze_images.py) once for
  the whole image pool and refreshes `analysis/image_analysis.csv`. The
  `Images staged` line reports the batch count and flags unreadable inputs
  whose dimensions could not be recorded. Text-only imports skip this work.
- Directory inputs are expanded non-recursively. After Step 1 conversion,
  pass the source file/directory once when generated Markdown lives beside the
  original source. If Step 1 used `-o` to write Markdown elsewhere, pass both
  the original source path/directory and the Markdown output path/directory.
- Distinct same-stem convertible sources in one `import-sources` call
  receive archive suffixes (`budget.xlsm` → `budget_2.xlsm`). Markdown, conversion
  profiles, `_files/` assets, and PPTX analysis follow the archived stem.
  Pre-existing Markdown and explicitly supplied same-stem Markdown still
  suppress automatic conversion; PPTX intake still keeps each deck separate.
- When an imported Markdown companion directory is renamed, only local
  Markdown link/image destinations into that directory are rewritten, including
  percent-encoded paths and reference definitions. Prose, code, link labels,
  titles, and external URLs keep their original text.
- A projects-local supplied source directory left strictly empty after import
  (or empty from the start) is removed; every directory outside `projects/`
  remains untouched. `--copy` never removes directories.
- Files already under `projects/` move into `sources/` by default. Pass `--copy`
  to preserve them in place.
- `--move` and `--copy` are mutually exclusive.
- In Guided Mode, `design_spec.md` is the source of truth. New runs write the full
  10-section plan: record confirmed constraints in normal headings and mark
  AI-authored unrestricted sections or subsections `(Reference)` (older specs may
  omit unrestricted sections). `compile-lock` skips every `(Reference)` H2 section
  in the allowed set (`§III`–`§VII`, `§IX` when `Outline Mode: unrestricted`, and
  `§X`) and `(Reference)` H3–H6 subsections inside `§III`–`§VII` and `§X` (including
  CommonMark closing-hash headings and case-insensitive `(Reference)` suffixes) so
  only explicit restrictions enter `spec_lock.md`. Illegal `(Reference)` tags on
  reserved sections (`§I`, `§II`, `§VIII`, `§XI`, `## Forbidden`, `## pptx_*`,
  `## page_*`), duplicate reserved H2 sections, nested `(Reference)` subheadings
  inside planned `§IX` Slide blocks, or `Images (binding)` inside a Reference `§IX`
  fail validation before lock compilation. In §I, `Outline Mode` defaults to
  `planned` for older specs. An `unrestricted` outline accepts a mutable
  `## IX. Content Outline (Reference)` working outline (or an omitted §IX in older
  specs) without locking slide count or `page_rhythm` (a planned outline rejects
  `(Reference)` on §IX). `compile-lock` validates the spec and atomically derives
  `spec_lock.md`. Its JSON receipt lists the path, outline mode, page count and
  which sections are locked or unrestricted. Both explicit outline modes require
  non-empty `Required Coverage`, `AI Image Acquisition Path`, `Spec Refinement`,
  `Speaker Notes`, `Custom Animations` and `Narration Audio` in §I.
  Write each prohibition under `## Forbidden` as `- <rule> (user)`.
- For structured reuse, record `Template Reuse Scope` (`layout` or `mirror`)
  and `Template Adherence` (`strict` or `adaptive`) in §I. Declare the installed
  SVG basename in each planned §IX Slide's `Prototype` field. A complete
  numbered one-to-one roster also permits automatic matching. Adaptive changes
  can declare `## pptx_layouts` and `## page_pptx_layouts` mappings.
  Visual-only reuse (`style` or `visual-only`) compiles to flat mode.
- §I `Image Usage` accepts `unrestricted`, `none` or a comma-separated selection
  of `provided`, `ai`, `web` and `placeholder`. Supplied images use `user` in §VIII.
  `provided` also permits local `script` outputs. With `none`, omit §VIII
  and any on-demand image placements, including `geo_map.py` maps.
  `AI Image Acquisition Path` accepts `auto`, `api`, `host-native` or `manual`.
  Only projects excluding AI may use `none` for this path. Multiple §VIII
  tables can use separate headers and escaped pipes (`\|`) in descriptions.
- `scaffold-spec` is an optional starting point. The standalone `scaffold-lock`
  command supports older manually maintained artifacts. Both require a resolved
  registered format and refuse to overwrite an existing file.
  For a current Guided project, use `compile-lock` after approval.
- `validate` parses the existing Markdown artifacts against
  `templates/schemas/design_spec.schema.json` and
  `templates/schemas/spec_lock.schema.json`. It reports missing sections and
  fields, including planned slides' `Audience move` and `Relationships` lines,
  illegal enums, malformed page keys, and unmet conditional sections.
  Built-in selectors and optional custom references must resolve to the matching
  mode, visual-style or image-rendering catalog. Only custom selections accept
  reference lists, and each list must contain distinct IDs. System emoji select
  no bundled SVG library and compile to `icons.library: none`.
  Validation leaves both files unchanged. It checks the compiled projection
  for current versioned specs and reports a missing or stale lock. A lock with
  `## project` requires `design_spec.md`. Validation never reopens `confirm_ui/result.json`.
  Review the spec against the confirmed choices before compilation. For
  structured template use, strict input prototypes must match their assigned
  Master/Layout; adaptive input prototypes retain the assigned Master while a
  new output Layout already declared by Strategist is cross-validated after its
  generated SVG exists.
  Direct-authored current artifacts and optional scaffolds carry the schema
  marker. Markerless legacy artifacts are left on
  their prior validation path with a warning;
  malformed or unsupported markers are errors.
- `import-sources` enriches PPTX-family content inputs under `analysis/` with
  per-deck `<stem>.identity.json` / `<stem>.slide_library.json` plus the shared
  multi-deck index `source_profile.json` (`decks[]`).
  Multi-deck per project: `<stem>` is the archived stem, including any collision
  suffix. Each deck gets its own artifacts and `decks[]` entry; re-running
  intake for an existing archived stem replaces its entry.

### Inspect one-off visual references

In Quick or Guided Mode, pass any mix of local PPTX, PDF and static PNG, JPG,
JPEG or WebP files to study their visual design. Keep reference-only files out
of content conversion, research and `import-sources`. Enumerate content files
in mixed directories. For recurring use, see [Create Template](../../workflows/create-template.md).

```bash
python3 scripts/preflight.py --profile quick --source "sales.xlsx" --require pdf-reference
python3 scripts/project_manager.py inspect-reference "projects/demo" "Brand.pptx" "Report.pdf" "Chart.png" --json
python3 scripts/project_manager.py inspect-reference "projects/demo" "Report.pdf" --pages 1,3-5,12 --json
python3 scripts/project_manager.py inspect-reference "projects/demo" "First.pdf" "Second.pdf" --max-pages 8
```

The project must exist. Each distinct resolved path gets an isolated
`analysis/reference_decks/<slug>/` workspace, in input order. Same-stem files
get suffixes such as `_2` and `_3`. Reinspection replaces that source's workspace,
including its previews. Include earlier page numbers to keep them. Publication is
per file. A failed inspection keeps that file's previous results and any earlier
successful updates. Project-level `sources/`, `images/` and `svg_output/` stay unchanged.

`analysis/reference_decks/index.json` lists all inspected references. With
`--json`, stdout is a single line containing `index_path` and this call's
`references` (or `error` on inspection failure). Each entry gives `source_type`,
`source_path`, `summary_path` and ordered `contact_sheets`. Output paths are
project-relative except for `slides[].svg_file` and `pages[].preview_file`,
which are relative to `output_dir`.

**Preview sheets** — Review all sheets in order before choosing close-ups.
Up to 16 pages share `preview/contact_sheet.png`. Longer selections use
`preview/contact_sheet_01.png`, `preview/contact_sheet_02.png`, … in groups
of 16 (4 × 4). Badges retain original page numbers. In `summary.json`, the
index and the JSON receipt, `contact_sheet` points to the first sheet.
Skipped or unavailable previews return `contact_sheets: []` and `contact_sheet: null`.
`--skip-preview` omits page PNGs and preview sheets. PDF and image summaries
contain no body text or OCR. Visible text remains in previews. Never treat
previews as slide assets or facts.

**PDF selection** — Inspect every page by default (`sampling.method: all`).
Only PDFs exceeding `--max-pages` (a positive integer, default 100) use
`uniform` sampling with a warning. It includes both ends, or only page 1 for
a limit of 1. Use `--pages` to cover omissions or request details from one PDF
(`explicit`). One-based numbers and inclusive ascending ranges are deduplicated
in document order without a cap. Other formats may accompany the PDF.
Both options require a PDF and cannot be combined.

- `page_count` covers the whole file. `sampled_pages` and `pages` describe the
  selection, including displayed dimensions in points, rotation and orientation.
- `preview_mode` is `full` for up to 16 selected pages or any explicit `--pages`
  list. Individual PNGs use a 1440 px long edge (`preview/png/p0008.png`).
  Larger automatic selections use `overview` with sheets only (`preview_file: null`).
  Rerun with `--pages 1,3,21,57` for selected layouts after reviewing all sheets.
  This replaces the overview. `--skip-preview` takes precedence and sets `skipped`.
- PyMuPDF (`full`) counts fill, stroke and visible text colors, fonts and sizes.
  Each `count` measures declarations or spans and `page_count` measures coverage
  across selected pages. Font resources are separate from observed usage.
- Without compatible PyMuPDF, Poppler needs both `pdfinfo` and `pdftoppm`.
  Expect `analysis_level: raster`, warnings and `null` for unavailable statistics.
  Rendered pages supply `top_pixel_colors` unless previews are skipped.
  Optional `pdffonts` lists font resources. Damaged or password-protected inputs
  do not trigger fallback. Content PDFs still require PyMuPDF via `--source`.

**Static images** — Pillow validates the actual format and rejects animations,
multiple frames and unsafe pixel counts. Dimensions in pixels reflect EXIF
orientation. The normalized PNG and `top_pixel_colors` use a white backdrop.
`share` estimates the fraction of sampled pixels. `top_fonts` is `null`.

**PPTX** — The [template importer](../pptx_template_import.py) keeps its own
`sources/source.pptx` copy inside the reference workspace.

- `summary.json` gives canvas and structure counts, theme colors and fonts,
  the 12 most frequent six-digit colors and 8 most frequent font stacks declared
  in `authoring-svg/slide_*.svg`, and per-slide layouts, text samples and images.
  Inspect `svg/` and `analysis/manifest.json` for master and layout details.
- `reusable_images` lists extracted assets by descending area with dimensions,
  aspect ratio, byte size, slide numbers, and master/layout provenance
  (`used_in_masters`, `used_in_layouts`, `from_master_or_layout`).
  `canvas_sized_image_count` counts assets at least as wide and tall as the
  reference canvas; `master_layout_image_count` counts assets referenced by a
  master or layout. When raster assets exist, Pillow also renders a compact
  `assets_sheet.png` thumbnail sheet (`assets_sheet`) with `[M/L]` tags and
  zero LibreOffice dependency.
- A successful LibreOffice render sets `preview_status` to `passed` and writes
  slide PNGs and preview sheets. A temporary copy makes hidden slides visible
  for the preview so numbers stay aligned. With `--skip-preview` the status is `skipped`.
  Without LibreOffice it is `skipped_no_libreoffice`. A render error returns
  `failed` with a short `preview_error`. Skipped and failed previews keep
  the extracted visuals.

### Adapt a finalized project to another canvas

Use `adapt` to inspect an existing PPT Master project read-only or derive one
isolated Quick Mode child project for another registered canvas format. See
[`adapt-format.md`](../../workflows/profiles/adapt-format.md).

```bash
python3 scripts/project_manager.py adapt "<parent_project>" --to xiaohongshu --purpose carousel --dry-run --json
python3 scripts/project_manager.py adapt "<parent_project>" --to xiaohongshu --purpose carousel \
  --name "tea_cards" --dir "projects" --source "sources/source.md" \
  --asset "images/ground_paper_light.jpg" --expect "<input_digest>" --json
```

- `--dry-run` is strictly read-only on the parent project (including
  `validation/workflow.log`, even via symlinked entrypoints or inherited
  `PPT_MASTER_PROJECT_PATH`). It computes a deterministic SHA-256
  `input_digest` over eligible non-symlink parent files, lists selectable
  `sources/` entries (grouping Markdown `<stem>_files/`, `<stem>.facts.json`,
  and `<stem>.conversion_profile.json` companions and flagging embedded
  `### Speaker Notes` or hidden-slide markers), top-level `images/` assets with
  dimensions, provenance, lineage (`derived_from`, `source_sheet`,
  `reference_image`), and slide usage, project `icons/`, bounded
  `strength: "reference"` visual observations from validated non-symlink
  `svg_output/*.svg` files, and explicit `gaps`.
- Without `--dry-run`, `--expect <input_digest>` is required and checked both
  before staging and after copying to fail closed on parent TOCTOU drift.
  `adapt` rejects parent/child nesting, symlink escapes, nested or
  case-ambiguous `--asset` paths, path traversal, and existing destination
  overwrites, then stages the entire Quick Mode child in an exclusive sibling
  temporary directory and publishes atomically under a directory lock.
- Only explicitly selected `--source` / `--asset` / `--icon` files (or
  `--all-sources` / `--all-assets` / `--all-icons`) are copied as regular
  files. Selected Markdown sources retain their companion directories and
  sidecars; selected images preserve full upstream `images/image_sources.json`
  provenance (decoupling parent-only `source_path` and marking historical
  `source_sheet` / `reference_image` refs), pull available `derived_from`
  originals automatically, reserve missing lineage filenames against supplement
  squatting, install inherited `image_manifest.json` entries before refreshing
  `analysis/image_analysis.csv` once after all merges.
- `--supplement` accepts standalone local regular non-symlink files strictly
  outside both parent and child directories (no directories or URLs). Each
  supplement package receives a collision-free stem so newer same-stem
  documents convert cleanly without reusing stale parent Markdown or fracturing
  `.facts.json` pairings; cross-project image supplements must inherit verified
  upstream provenance or fail closed; any conversion failure aborts staging
  without publishing `prepared`. Parent `backup/`, `exports/`, `validation/`,
  `svg_output/`, `svg_final/`, `animations.json`, `analysis/reference_decks/`,
  `confirm_ui/`, and `spec_lock.md` are never copied.
- The child records its derivation manifest in `analysis/adaptation.json`
  (`schema: "ppt-master.adaptation.v1"`, `output.status: "prepared"`) using
  portable relative references so the child remains standalone even if the
  parent directory is later moved or deleted.
- After authoring slides, run `project_manager.py adapt-uses <child_project> --uses <json_or_-> --json`
  to validate and record page-level source spans (`L<n>`, `L<n>-L<m>`,
  `fact:<id>`, or `heading:<text>` with deterministic `span_sha256` and
  verified `P<NN>` slide keys) in `analysis/adaptation.json`.
- `project_manager.py quick-verify` and `svg_to_pptx.py --quick-generate` read
  `target.format` from `analysis/adaptation.json` to enforce the target canvas
  dimensions and advance `output.status` to `verified` and `published` (with
  `verified_revision` bound to `draft_sha256` and `published_pptx`).

### Verify a Quick or Guided Mode draft

```bash
python3 scripts/project_manager.py quick-verify "<project_path>" [--mode {auto,quick,guided}] \
  [--native-charts-and-tables] [--with-notes | --no-notes] \
  [--animation-config PATH | --with-animations | --no-animations] \
  [-a EFFECT] [--animation-duration SEC] [--animation-trigger START] [--animation-stagger SEC] \
  [-t TRANSITION] [--transition-duration SEC] [--auto-advance SEC] [--kiosk] \
  [--recorded-narration DIR] [--narration-audio-dir DIR] [--use-narration-timings] \
  [--narration-padding SEC] [--narration-start-floor SEC] [--inherit-motion-from REPORT] \
  [--conversion-trace [PATH]] [--reflow-text] [--no-merge] [--image-sizing {cap,display}] \
  [--skip-preview] [--skip-expand] [--json]
```

Use [`quick-verify`](../project_management/quick_verify.py) for either mode.
The default `--mode auto` selects Guided Mode for a versioned Design Spec or
an existing lock. A missing lock for a versioned spec blocks verification
before expansion. Run `project_manager.py compile-lock` and then `validate`.
Other projects use Quick Mode. Explicit `--mode quick` and `--mode guided` take precedence.

The command stops at the first hard failure and leaves publication to the caller.

1. Scan `svg_output/*.svg` once and run the required [inline expanders](./svg-pipeline.md#inline-expansion)
   in order. `--skip-expand` skips detection and expansion while retaining the native effect scan.
2. Run `svg_quality_checker.py <project_path> --canonical-authoring --stage final --receipt json`
   and read `validation/svg_quality_report.json`. Guided Mode checks the compiled
   projection, page count and required assets. A missing `Needs-Manual` asset
   blocks release. Both modes require unique consecutive page numbers starting
   at 01. Quick Mode adds `--quick-generate` and checks active required tasks
   in `images/image_queries.json` and `images/image_prompts.json`.
   `Needs-Selection` and `Needs-Manual` block release even when the file exists.
   Skipped, cancelled and replanned tasks are excluded. Warnings are advisory.
3. Split `notes/total.md` when present and reconcile `notes.pages` with the
   actual embedded notes slides in `draft.report.json`. Guided §I
   `Speaker Notes` enabled requires the file and a non-empty body per slide.
   Disabled suppresses stale notes. When notes are neither required nor
   disabled and `notes/total.md` is missing, the draft embeds matching
   non-empty per-page files (exact stem match or exact legacy `slideNN` /
   `slide_NN` alias) and reports `notes.status` as `embedded` with the actual
   embedded page count (otherwise `absent`). Override with `--with-notes` or
   `--no-notes`.
4. Validate the selected animation file. Guided §I `Custom Animations` enabled
   requires a sidecar. Disabled keeps existing `animations.json` settings.
   Without a sidecar or an explicit motion choice, it passes `-a none` and
   preserves the default transition.
   Use `--with-animations` to require it or `--no-animations` for static output.
   Static verification still parses the JSON and checks slide advance timings.
   Quick Mode follows the current request and available sidecars.
   In Guided Mode the command also attempts to run `finalize_svg.py` to
   build `svg_final/`. Missing or failed preview generation leaves `svg_final`
   as `skipped` and still allows the native draft to use `svg_output/`.
5. Run `svg_to_pptx.py <project_path> --draft` with the selected export flags.
   Only Quick Mode adds `--quick-generate`.
   Playback, timing, narration and trace options use the exporter’s argument constraints.
   `-a`, `--animation` and `--animation-effect` are aliases. The draft is `validation/preview/draft.pptx`.
6. Render the PDF, ODP and contact sheet when LibreOffice is available.
   `preview_status` is `passed`, `skipped` for `--skip-preview`, or
   `skipped_no_libreoffice` when unavailable. A rendering failure stops the run.
   LibreOffice Impress cannot render Office 2016+ ChartEx (`cx:chart`). For
   `chartex_slides`, review the separate SVG references listed in
   `chartex_svg_previews` (`validation/preview/chartex_svg/slide-NN.png`) when
   available, or check the charts in PowerPoint.
7. Check the draft with this run's PDF and ODP if rendered. Write
   `validation/preview/delivery_receipt.json`. Zero blockers allow publication
   even with advisories.

The default output is a short text summary. `--json` emits one compact object
with the resolved `mode` (`quick` or `guided`), `svg_final` (`generated` or `skipped`),
`status`, `failed_step`, `expanded`, `slide_count`, `checker` (passed, total, errors, warnings
as file counts, optional `warning_diagnostics` as total warning diagnostics, p50_pt, nonzero carrier counts,
optional [framing telemetry](./svg-pipeline.md#framing-telemetry),
compact `typography` percentiles and `by_category`, optional `font_notes` and
grouped `warning_summary`), `notes` (status and pages),
`animations`, `draft_pptx`, `postflight`, `preview_status`, `contact_sheet`, `delivery` (status,
blockers and warnings) and `publish_command`. A failed step returns exit 1 with
`status: failed`, the step name and a bounded `error` message.
Read `postflight.status`, `quality_gate`, `slides`, `warning_categories` and
`warnings` for the export checks summarized under `[POSTFLIGHT]` in text mode.

When present, `unpreviewed_effects.pages` lists 1-based slide numbers by authoring
control (`camera`, `reflection`, `bevel`, `soft_edge`, `warp`). Its `note` explains
the LibreOffice preview limitation. The field also applies when rendering is
skipped. If the receipt exceeds its budget, `unpreviewed_effects.truncated`
flags lists shortened to the first and last four pages per effect.

`checker.typography.by_category` gives `pct_chars` and `p50_pt` for each visible
category (`body`, `table`, `footer_source`). A readability signal adds
`smallest_slides` and `densest_slides`. Each distinct painted font stack is
checked once. `checker.font_notes` reports local preview substitutions or
old-style numerals in use. These observations leave export fonts and warning
thresholds unchanged. The JSON receipt trims optional samples to stay below
2,400 UTF-8 bytes and sets `truncated: true` whenever any warning rules, file
lists, samples, paths, or errors are shortened. See
`validation/svg_quality_report.json` for full metrics.

When `preview_status` is `passed`, inspect the returned contact sheet once.
Make at most one round of visual repairs and rerun `quick-verify` after changes.
Skip visual review when rendering was skipped. Never rely on an old preview.
Only request `--also-pdf` with a verified PDF from the same draft.
On success (`status: passed`, exit 0), run
`python3 scripts/svg_to_pptx.py "<project_path>" --publish-draft`. Publication
copies the verified bytes. The `_native_charts_tables.pptx` suffix applies when
the draft actually contains native charts or tables. No export flags need repeating.

### Reconstruct a finished deck

```bash
python3 scripts/project_manager.py reconstruct-spec projects/demo --json
python3 scripts/project_manager.py reconstruct-spec projects/demo --output-dir reports/demo
```

The command reads local files only. Quick Mode and Guided Mode share
one archive format, with or without a planned outline. The only output is
`analysis/design_spec.as-built.md` or `<output-dir>/design_spec.as-built.md`.
Running it again replaces that draft. It leaves the root spec, lock, SVGs and
validation reports untouched. The JSON receipt contains `path`, `page_count`
and `unknown_fields`. An error produces an `error` object and a nonzero exit.

The draft follows the Design Spec sections. Its planned §IX lists the finished
`svg_output/` roster in numeric filename order. Original Outline Mode records
how planning started when known. Each slide preserves observed text and names
its title source. Title placeholders take precedence over speaker-note headings,
existing outline titles, semantic IDs, short nonnumeric text near the top and
finally the SVG filename. Font size never selects a title.

The archive separates observed styles, icons, image paths, native chart and
table markers, math, links, notes and animation settings from prior decisions.
It reads `notes/total.md`, split notes, `animations.json` and
`images/image_sources.json` when available. Only the matching project image
path receives a credit. A same-named file under `sources/` has independent
provenance. Only a final, confirmed `confirm_ui/result.json` supplies UI evidence.
The receipt preserves `reference_doc` and `custom_requirements` as confirmation
evidence. §VIII records local project files as existing inputs in a five-column
table. Non-project assets require import before promotion. Observations alone
cannot establish mandatory placements or authorize new acquisition.

Resolve unknowns, verify inferred titles and asset provenance, and remove
archive annotations. Save the cleaned `design_spec.md`, complete any requested
`spec_review` and obtain approval before compiling. Then run the following commands.

```bash
python3 scripts/project_manager.py compile-lock <project_path>
python3 scripts/project_manager.py validate <project_path>
python3 scripts/project_manager.py quick-verify <project_path> --json
```

Resolve diagnostics and generate a fresh quality report. Never reuse a report
from before the revision.

### On-demand page execution view

`page-context` projects `design_spec.md` and `spec_lock.md` into one compact
current-page view on stdout. The default command is read-only; `--pretty`
changes JSON formatting only. The command checks the compiled projection,
honors the declared page-count ceiling even during authoring, and includes
both bare and kind-qualified installed template specs in its tracked inputs. Slide headings at H3–H6 remain readable by the projector. Normal
generation retains the complete planning artifacts once per valid execution
context and does not invoke this command before every page; use it only for an
explicit diagnostic, routing check, or context-usage measurement.

Each invocation deliberately includes the bounded `global` anchor set as a
cross-page continuity view, not a color/font allowlist. `lock_source` binds that projection to the current
`spec_lock.md` SHA. `page_context` contains the current §IX brief, rhythm,
resources, and conditional template or visualization assignment. In
`reference_set`, file entries carry `kind`, scoped path, SHA, and
`once-per-execution-context` policy for Design Specs, prototype SVGs and
selected Chart/Table SVGs. A `visualization-generator` entry carries its
canonical reference and generator metadata without a file path or SHA.
Retired Structure keys appear only as page-local legacy intent. The project
Design Spec additionally carries
`same_context_edit_policy: targeted-readback-and-rebind`: when the current main
agent makes a bounded repair in a valid uncompacted context that preserves
roster/order/identity/communication, it reads back only the exact changed
fragments and validates them before continuing. Fresh, compacted, external,
unknown, or mismatched changes require one complete Design Spec and lock read.

The deprecated `--bundle` flag remains accepted as a compatibility no-op. It
never appends a Design Spec, prototype SVG, chart SVG, manifest, or text-slot
sidecar to stdout.

The projection keeps project-specific forbidden rules. See
[`executor-base.md`](../../references/executor-base.md) for SVG and icon references. Image rows are selected from
the current §IX brief, explicit §VIII page assignments, and mirror prototype
references. When those sources assign images elsewhere but not to the current
page, the view excludes those assigned images. Any still-unassigned legacy
image remains in a compatibility subset; `confirmed-none` is emitted only when
all locked images have a deterministic assignment elsewhere.

Mirror materialization may publish deterministic
`ppt-master.template-text-slots.v2-min` diagnostics. They are not page-context
or model inputs. The complete SVG remains the sole template authority; checker
and structured export validate output attributes, text/tspan topology, and
referenced-resource hashes against it internally.

`--record-usage` writes a derived snapshot to
`analysis/page-context/P<NN>.usage.json`. It hashes every input, measures the
exact compact stdout, and records the reference fingerprints. `tiktoken` is
loaded lazily with `o200k_base`; when unavailable, the command still succeeds
and records bytes, characters, hashes, and `tokens: null`.
`page-context-report` summarizes only fresh snapshots and identifies stale or
token-unavailable pages plus unique referenced files. Telemetry may be partial;
it does not measure once-loaded references, source reads, or other session
context.

### Canvas formats and aliases

`project_manager.py init`, `svg_quality_checker.py` (including `--all`) and
`svg_to_pptx.py` share the `--format` vocabulary in
`project_utils.CANVAS_FORMAT_ALIASES`. The position calculator uses `--canvas`.
Design Spec §II `Format` and Layout/Deck `canvas_format` accept the same aliases.
For example, `16x10` means `ppt1610` and `yt_banner` means `youtube_banner`.
The resolved preset's exact viewBox still applies. Custom canvases specify
`0 0 W H` directly, with each new dimension an integer from 96 to 5376 px.

The registry groups presets by use.
- Presentations: `ppt169`, `ppt43`, `ppt1610`
- Social posts & verticals: `ig_portrait`, `xiaohongshu`, `moments`, `story`, `pinterest`
- Covers, link cards & headers: `wechat`, `og_card`, `fb_cover`, `banner`, `youtube_banner`, `social_header`, `linkedin_banner`
- Print, cards & e-commerce: `a4`, `a4_landscape`, `letter`, `letter_landscape`, `invitation`, `business_card`, `ecommerce_detail`
- Displays & signage: `cinema219`, `ultrawide`, `rollup`

Keep Facebook cover text within `x=133..687` for mobile. Frame a short YouTube
channel title inside the central 1546×423 area. `linkedin_banner` fits personal
profiles. `ecommerce_detail` is a 1:2 product detail module or mobile promo strip.

Print presets supply proportional SVG coordinates. PPTX export maps 96 px
to one inch. Scale the output proportionally to the target paper, card or
standee at print time. For example, `business_card` targets a US 3.5×2 in
card (7:4), and `rollup` targets a 2:5 standee.

Examples:

```bash
python3 scripts/project_manager.py init my_presentation
python3 scripts/project_manager.py validate projects/my_presentation_20251116
python3 scripts/project_manager.py info projects/my_presentation_20251116
python3 scripts/project_manager.py init my_widescreen --format ppt169
python3 scripts/project_manager.py scaffold-spec projects/my_widescreen_ppt169_20251116  # optional
# Complete design_spec.md and any requested review first.
python3 scripts/project_manager.py compile-lock projects/my_widescreen_ppt169_20251116
python3 scripts/project_manager.py validate projects/my_widescreen_ppt169_20251116
python3 scripts/project_manager.py page-context projects/my_widescreen_ppt169_20251116 P07 --record-usage
python3 scripts/project_manager.py page-context-report projects/my_widescreen_ppt169_20251116
```

## `workflow_transcript.py` and `workflow_log.py`

Project initialization creates `validation/workflow.log` and records its own
milestone. Run later project-scoped Python tools normally:

```bash
python3 scripts/<tool>.py <project_path> <args...>
```

Their shared CLI bootstrap discovers the existing project log from the working
directory or command arguments. `workflow_transcript.py` records a UTC command
envelope plus explicit error/failure and receipt/report lines, bounded
warning/OK/stderr samples, limited summary context, and per-run omission counts;
no outer launcher or second Python process is used. It leaves full output on
the original console instead of copying it into the audit log. Commands before
project initialization are not backfilled. Binary-buffer writes, hidden child
output, and detached service activity are not recorded; Confirm UI and live
preview retain detailed output in their component `server.log` files. Their
shared detached-process launcher disables automatic workflow recording in the
long-running child while preserving the short foreground launcher's own record.

For a Python helper whose arguments and working directory do not identify the
active project, set the routing signal on the same command:

```bash
PPT_MASTER_PROJECT_PATH="<project_path>" python3 scripts/<helper>.py <args...>
```

This variable selects only the destination transcript; it does not authorize
the helper to read project artifacts or change its ownership.

Append a manual note only when an important audit detail has no owning command
output:

```bash
python3 scripts/workflow_log.py <project_path> "<material audit detail>"
```

Suitable notes include a material stage handoff or rework reason, a
user-approved exception, or a manual recovery choice. Do not duplicate
artifact contents, routine page progress, or private reasoning.

The log is append-only audit evidence. It is not a complete console transcript,
stage, quality, or artifact authority and is not read during normal generation
or resume. Inspect it only when the user explicitly requests a run review. An
automatic recording failure emits a warning but does not change the Python
tool's result; an explicit manual entry that cannot be written exits non-zero.

## `project_utils.py`

Shared helper module used by other scripts.

Typical use:

```python
from project_utils import get_project_info, validate_project_structure
```

You can also run it directly for quick checks:

```bash
python3 scripts/project_utils.py <project_path>
```

## `batch_validate.py`

Batch-check project structure and compliance.

```bash
python3 scripts/batch_validate.py projects
python3 scripts/batch_validate.py --all
python3 scripts/batch_validate.py projects --export
```

Use this for multi-project health checks before release or cleanup.

## `generate_examples_index.py`

Rebuild the examples `README.md` index. The example projects live in the separate
[ppt-master-examples](https://github.com/hugohe3/ppt-master-examples) repository.

```bash
python3 scripts/generate_examples_index.py <path-to>/ppt-master-examples/examples
```

## `pptx_template_import.py`

Unified PPTX preparation entry point for `/create-template`.

```bash
python3 scripts/pptx_template_import.py <template.pptx>
python3 scripts/pptx_template_import.py <template.pptx> -o <output_dir>
python3 scripts/pptx_template_import.py <template.pptx> --manifest-only
python3 scripts/pptx_template_import.py <template.pptx> --skip-manifest
python3 scripts/pptx_template_import.py <template.pptx> --embed-images
python3 scripts/pptx_template_import.py <template.pptx> --inheritance-mode both
python3 scripts/pptx_template_import.py <template.pptx> --inheritance-mode flat
python3 scripts/pptx_template_import.py <template.pptx> --inheritance-mode layered
```

Notes:
- Extracts package resources into semantic workspace directories
- Summarizes slide size, theme colors, font metadata, and per-master theme metadata
- Resolves slide / layout / master relationships from OOXML relationships; every master and layout is included even when no sample slide currently references it
- Generates `analysis/manifest.json` (source facts and resource inventory), `analysis/native_structure.json`, `sources/source.pptx`, `validation/conversion-report.json`, populated semantic resource directories, and shape-level SVGs under `svg/`
- **SVG output defaults to the layered authoring source** (`--inheritance-mode layered`):
  - `svg/` — layered template view for designers: every master and layout in the deck rendered once as `svg/master_*.svg` / `svg/layout_*.svg` (including ones no sample slide currently references); `svg/slide_NN.svg` contains only that slide's own shapes; `svg/inheritance.json` records parentage plus source-owned `showInheritedShapes` / `showMasterShapes` booleans.
  - `svg-flat/` — optional verification view emitted only by `--inheritance-mode both`: each `slide_NN.svg` is self-contained (the effective visible Master/Layout contributions plus Slide-local content painted into one file), so opening any slide in isolation shows the full page like PowerPoint would. Background inheritance remains independent of inherited-shape visibility. Useful for previews, screenshots, and "did this slide actually render correctly" sanity checks.
- `analysis/manifest.json` records `svgFile` for slides / layouts / masters, `flatSvgFile` for slides when `svg-flat/` exists, placeholder type / index / geometry / base style, a resource map used by SVG `href` values, and common images reused through slide / layout / master inheritance. Placeholder semantics keep `subTitle`, `obj`, `media`, and `dt` distinct as `subtitle`, `object`, `media`, and `date`.
- `validation/conversion-report.json` owns tolerant source-recovery diagnostics; it is not a cache or a duplicate of the structural manifests
- Layered slide SVGs keep only the slide's own background; inherited master / layout backgrounds stay in the corresponding master / layout SVGs
- Placeholder guides are intentionally lightweight in `svg/` master / layout files; `svg-flat/` hides those guides and is the visual preview source
- Charts, SmartArt, diagrams, and OLE objects become typed placeholders in `svg/`; `svg-flat/` shows a preview image with a corner badge when one exists, otherwise a visible placeholder. Tables are converted into real SVG content.
- Pass `--inheritance-mode both` to add `svg-flat/`, or `--inheritance-mode flat` for a self-contained projection-only `svg/` tree without master/layout/inheritance files. Imported-deck round-trip uses the separate `authoring-svg-flat/` contract.
- SVG export reads OOXML directly via `pptx_to_svg` — no PowerPoint or Keynote dependency, runs on any platform
- `<image>` elements in `svg/` reference files in `images/` directly; raster images and SVG/EMF/WMF image media share that directory. Pass `--embed-images` to inline them as data URIs instead.
- External linked images and missing media are strict failures. Office vector media such as EMF / WMF are converted to PNG previews when the local toolchain can do so; otherwise the import fails instead of silently dropping content.
- Required in `/create-template` whenever the reference source is `.pptx`
- Default output directory is `<pptx_stem>_template_import/`
- Use `--manifest-only` when you explicitly want only the lightweight import output without slide SVG export
- Intended for template reference preparation, not for final 1:1 template delivery

Implementation note:
- Internal helpers for this workflow live under `scripts/template_import/`

## `error_helper.py`

Show standardized fixes for common project errors.

```bash
python3 scripts/error_helper.py
python3 scripts/error_helper.py missing_svg_output
python3 scripts/error_helper.py invalid_svg_naming file_name=cover.svg
```
