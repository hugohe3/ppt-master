---
description: Quick Mode (default for Generate PPTX) — full mental 10-dimension design_spec planning plus single-pass direct authoring without writing spec/lock files or pausing, using unrestricted mutable defaults, on-demand specialist tools, single-command quick-verify, and verified PPTX delivery.
---

# Quick Mode (default)

> **Unified authoring — full 10-dimension mental planning and direct SVG writing run in one uninterrupted pass** (CLI `--quick-generate`). No Confirm UI, `design_spec.md`, or `spec_lock.md`; unspecified choices start as mutable References in context, and flat exports auto-derive native PowerPoint theme tokens. For interactive confirmation, written specs, or `split` handoff, use [Guided Mode](../generate-pptx.md).

Choose native capabilities by content without quotas ([`executor-base.md`](../../references/executor-base.md) §1.3).

---

## 1. Profile Boundary & Efficiency Discipline

- **Unrestricted by default**: upfront user constraints bind; everything unspecified starts unrestricted without pausing (pause only on user interruption or an unresolved hard prerequisite). Never create root `design_spec.md`, `spec_lock.md`, or `confirm_ui/` artifacts; follow [`artifact-ownership.md`](../../references/artifact-ownership.md).
- **Production defaults** (explicit user instructions always win):
  - Ordinary slide decks: Speaker Notes **ON**, Custom Animations **ON** (`animations.json` + `--with-animations`; dense executive/consulting/policy/financial/research decks default to transition-only `-a none` without `animations.json` or `--with-animations` per [`animations.md`](../../references/animations.md)), Narration Audio **OFF**.
  - Static non-slide surfaces (print, stationery, covers, standees, static social cards per [`surface-archetypes.md`](../../references/surface-archetypes.md) §1): Speaker Notes **OFF**, Custom Animations **OFF** (pass `--no-notes --no-animations`).
  - Silent auto-running LED/signage: Speaker Notes **OFF**, Custom Animations **ON**. Recorded/narrated video follows [`video-design.md`](../../references/video-design.md) §3 (narration requires notes).
  - Image to PPTX keeps notes and animations **OFF** unless requested; Beautify follows [`beautify-pptx.md`](./beautify-pptx.md) §5.
- **Efficiency without cutting craft**: batch independent reads and commands, load specialists only on trigger, and use `describe`/`--help` before standalone CLI docs. Author Morph endpoints while writing slides (`executor-base.md` §1.3); load `animations.md` + `customize-animations.md` **only in §4** when motion is enabled (explicit static runs skip choreography and pass `--no-animations`).

---

## 2. Source Intake & Asset Prep

Apply [`visual-intent.md`](../../references/visual-intent.md) §§1–2 (including composition recall) before asset selection even on text-only briefs. Fast local tools (`geo_map.py`, `image_treat.py`, `svg_draft.py`) also run on demand in §3.

1. **Source intake** — set aside visual references per [`routing.md`](../routing.md) §4.
   - Topic-only or critical factual gaps → [`topic-research`](../stages/topic-research.md) (facts JSON is the sole URL authority; closed/Image-to-PPTX corpora stay within source material).
   - Image to PPTX frames → skip `source_to_md.py`; write `analysis/reconstruction_inventory.json`.
   - PDF / Office / XLSX / PPTX / EPUB / HTML / URL → `python3 "${SKILL_DIR}/scripts/source_to_md.py" <inputs...>` (orientation check per [`conversion.md`](../../scripts/docs/conversion.md)). CSV/TSV/Markdown → read directly.
   - Load [`video-design.md`](../../references/video-design.md) now if delivery is recorded, self-running, video-directed, or carries a literal narration script.
2. **Template branch** (Image to PPTX stays free design):
   - **Exact workspace root(s) supplied** (≤1 per kind): load [`apply-template-workspace`](../stages/apply-template-workspace.md), run read-only preflight, and pass structure owner's exact registered canvas (Layout before Deck; explicit user canvas wins) to `init --format` when registered.
   - **No exact root**: free design (bare style/template words are brief cues only).
3. **Initialize & import**:
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" init <project_name> --quick-generate [--format <registered_format>]
   # Import content files, directories, URLs or research pairs only. Skip for pure chat text.
   python3 "${SKILL_DIR}/scripts/project_manager.py" import-sources <project_path> <sources...> [research_pair...]
   ```
   `import-sources` stages local images, baseline `images/image_sources.json`, and `analysis/image_analysis.csv` — do not hand-write `image_sources.json` for already-imported files. Check `skipped`, keep EMF/WMF native, drop extracted ad/QR boilerplate, install supplied templates (`apply-template-workspace`), and segment any literal narration script into `notes/total.md` verbatim before P01.
   - **Visual references** → `python3 "${SKILL_DIR}/scripts/project_manager.py" inspect-reference "<project_path>" <refs...> --json`. Read each `summary_path` and review `contact_sheets` and details per [`routing.md`](../routing.md) §4 for hierarchy and rhythm. For PPTX, check `assets_sheet` if present. Copy only reusable generic brand/background assets from PPTX into `images/` and refresh `analyze_images.py`.
4. **Full 10-dimension mental planning (in active context — never write `design_spec.md` or pause)**:
   Load [`plan-core.md`](../../references/plan-core.md), [`visual-intent.md`](../../references/visual-intent.md), and [`canvas-formats.md`](../../references/canvas-formats.md) — plus [`surface-archetypes.md`](../../references/surface-archetypes.md) on non-slide, custom, non-presentation, or cross-format runs — and think through all ten `design_spec` dimensions silently (`plan-core.md` §§1–6) as mutable References:
   - **Free design** — Apply [`visual-styles/_index.md`](../../references/visual-styles/_index.md) §§2–3 (≥3 relevant leaves, no upper cap) and [`modes/_index.md`](../../references/modes/_index.md) when open; carry adopted shape language and motifs into §3.
   - **Composition recall** — Run `composition_recall.py` per `visual-intent.md` §2 (fresh `--preview "<project_path>/analysis/recall_options.png"` per call; pass `--frame` for non-default canvases), attach adopted handles (`studio:<page>`, `C<NNN>`, `B<NNN>`) to mental §IX `Composition` entries, check `asset_needs`/`tool_hint` before §2.5, and plan Morph endpoints per `plan-core.md` §4.1.
5. **Visual kit prep** — Build planned assets per `plan-core.md` §§5–5.1: curate supplied photos first and respect documentary identity; unless a §5.1 subject, aesthetic-fit, surface-fit, fidelity, or no-image reason rules them out, prepare reusable grounds, a targeted `Illustration Sheet` (`slice_images.py`), `geo_map.py` where geographic, and `icon_sync.py`. Never skip sourcing on text-only briefs or drop planned visuals merely because source photos exist.
   - **Image planning** → [`image-layout-patterns.md`](../../references/image-layout-patterns.md) §§2, 7.
   - **Web images** → [`image-base.md`](../../references/image-base.md) + [`image-searcher.md`](../../references/image-searcher.md) (`Needs-Selection`/`Needs-Manual` block export).
   - **AI images & slices** → [`image-base.md`](../../references/image-base.md) + [`image-generator.md`](../../references/image-generator.md) (apply §§2–3, §4.3–4.4, §7; if automation is exhausted, replan without AI, continue without pausing, and disclose).
   - **Icons** → pick one primary bundled library, run `icon_sync.py search-batch` + `icon_sync.py <project_path> <lib/name...>`.
   - After adding files under `images/`, refresh `python3 "${SKILL_DIR}/scripts/analyze_images.py" "<project_path>/images"` and verify terminal statuses.

---

## 3. Unified Design & Direct SVG Authoring

Before P01, load the [Executor Reference Bundle](../../references/executor-base.md#executor-reference-bundle) in one parallel batch (reusing §2 selections; includes [`shared-standards-core.md`](../../references/shared-standards-core.md), [`semantic-svg.md`](../../references/semantic-svg.md), [`image-layout-patterns.md`](../../references/image-layout-patterns.md), [`preset-shape-vocabulary.md`](../../references/preset-shape-vocabulary.md), [`chart-vocabulary.md`](../../templates/charts/chart-vocabulary.md), [`table-vocabulary.md`](../../templates/tables/table-vocabulary.md), [`icons/README.md`](../../templates/icons/README.md), selected leaves, and `surface-archetypes.md` when triggered) and run `text_measure.py calibrate` once.

- **Live Preview (interactive runs before P01, outside Image to PPTX)**: start `python3 "${SKILL_DIR}/scripts/svg_editor/server.py" "<project_path>" --live --daemon` without waiting and report its URL per [`live-preview`](../stages/live-preview.md) and [`failure-recovery.md`](../governance/failure-recovery.md) §1 (skip headless/automated unless requested).
- **Serial authoring**: author `01_*.svg` … `NN_*.svg` in `svg_output/` per `executor-base.md` §1.1 (materialize recalled studies and shaped/multi-window photo spreads via `svg_slide.py`; hand-write raw native SVG for other pages; keep shared exact `viewBox`, root `lang="<BCP-47>"`, and `data-pptx-page-role` on flat pages; installed Layout/Deck templates emit structured SVGs unless visual-only).
- **On-demand specialists (read ONLY when used)**:
  - Custom native data / validation → [`native-data-interface.md`](../../references/native-data-interface.md) §2.
  - Shape adjustments / raw preset SVG → [`native-shape-authoring.md`](../../references/native-shape-authoring.md).
  - Spatial topology → [`executor-structure.md`](../../references/executor-structure.md) + [`topology-assembly.md`](../../references/topology-assembly.md).
  - Complex image arrays → [`executor-image.md`](../../references/executor-image.md) §1 + [`image-layout-spec.md`](../../references/image-layout-spec.md) §4.
  - Structured templates → [`executor-structured.md`](../../references/executor-structured.md) + [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md).
  - Image to PPTX → [`image-to-pptx.md`](./image-to-pptx.md) §§4–7.
- **Early sanity gate (`7+` pages)**: author P01–P05 first, expand pending declarations per `executor-base.md` §3, and run `python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --quick-generate --canonical-authoring --stage early --receipt json` before writing P06. Review per `executor-base.md` §3.

---

## 4. Single-Command Verify, Bounded Check & Publish

1. **Charts verification (only if data charts exist)**: run Quick Mode branch of [`verify-charts`](../stages/verify-charts.md).
2. **Speaker Notes (when enabled)**: load [`executor-notes.md`](../../references/executor-notes.md) and write `<project_path>/notes/total.md`.
3. **Motion & sound (when custom motion is enabled or `animations.json` exists)**: load [`animations.md`](../../references/animations.md) + [`customize-animations`](../stages/customize-animations.md) after materializing targets per `executor-base.md` §3 and author `animations.json` (sound per `animations.md` §2.2).
4. **Single-command `quick-verify`**:
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" quick-verify "<project_path>" [--native-charts-and-tables] [--with-notes | --no-notes] [--with-animations | --no-animations] [-a none] [--auto-advance <s>] [--kiosk] [--conversion-trace <path>] [--image-sizing display] [--reflow-text | --no-merge] [--json]
   ```
   Pass `--with-notes` when enabled, `--with-animations` only with `animations.json`, `-a none` (without `--with-animations`) for transition-only playback, `--no-notes` / `--no-animations` when disabled (including static surfaces), and `--native-charts-and-tables` when native charts/tables or structured slots are intended. Quick Mode reads `svg_output/` directly (no manual `finalize_svg.py`); `quick-verify` runs needed expanders, final checker, notes/animation checks, `--draft` export, preview (auto-skipped without LibreOffice), and delivery check.
5. **Bounded visual inspection & publish (`exports/` holds ONLY final deliverables)**:
   - Cross-check flat previews against `unpreviewed_effects`. Apply `executor-base.md` §3 to the receipt and `delivery.wraps`; on vision hosts with `preview_status: passed`, inspect `validation/preview/contact_sheet.png` once and open `png/slide-XX.png` for flagged pages (never stale previews).
   - **Publish gate** — Resolve all blockers and clear defects; verify audience/register/surface fit (`visual-intent.md` §§1–2, `surface-archetypes.md` when triggered), wording, caveats, and template structure. Allow at most one visual repair pass after blockers clear, then promote the exact verified draft:
     ```bash
     python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft [--also-pdf]
     ```
     (`--also-pdf` only when requested **and** `preview_status: passed`; if LibreOffice is unavailable, report PDF blocked without running `--also-pdf`).
6. **Narration audio (if enabled)**: run [`generate-audio`](../stages/generate-audio.md) after validated export.
7. **Post-delivery revision**: revise affected SVGs per `executor-base.md` §3, notes, and `animations.json` (never regenerate AI images unprompted), rerun `quick-verify`, inspect revised pages, and `--publish-draft` (+ `beautify_inventory.py --verify` for Beautify).

Report deliverables, image sources, material `[POSTFLIGHT]`/delivery advisories, any no-AI replan, and a one-line summary of used vs omitted capabilities (grounds, slices, studies, native charts/tables/presets/diagrams/maps/icons) with each omission's concrete subject, aesthetic-fit, surface-fit, or fidelity reason. On request, run `python3 "${SKILL_DIR}/scripts/project_manager.py" reconstruct-spec "<project_path>" --json`.
