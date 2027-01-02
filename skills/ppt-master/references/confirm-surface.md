# Confirmation Surface and Payloads

Surface selection, UI→chat handoff/switch, and exact payload shapes for Strategist's two-stage constraint-first confirmation. Server lifecycle, ports, selection sidecars, and progression guards live in [`confirm_ui.md`](../scripts/docs/confirm_ui.md); launch/wait/shutdown commands live in [`generate-pptx.md`](../workflows/generate-pptx.md) Step 4.

## 1. Surface Decision

**Mandatory — before any UI command**: resolve the latest explicit surface instruction for this run (sticky: once confirmation runs in chat or switches to chat, keep chat for the rest of the run):

| Latest explicit instruction | Branch |
|---|---|
| User explicitly delegates confirmation | Confirm Stage-1 contract, template selection, and any supplied `reference_doc`; install selected templates; carry explicit user, template, or `reference_doc` constraints into Stage 2 while keeping every unspecified dimension **Unrestricted** (never invent 3 style candidates or artificial locks); then present one compact summary. Do not launch the page or fabricate UI receipts. |
| User asks/agrees to confirm in chat or declines the page | Run both stages in chat (Stage 1 covers canvas, language, template mode, optional `reference_doc`, and clearable contract fields; Stage 2 collects only the constraints the user wants to set while leaving everything else unrestricted). Never launch the page or `--wait-only`. |
| No explicit instruction | Use the browser confirmation page. |

- **Chat/delegated Stage-1 listing**: draft only facts already stated in the user request or sources (leave unstated prose fields blank), then present `free_design` vs `templates` (ordinary requests default to `free_design`; explicit template intent or any supplied root defaults to `templates`, preselecting only a sole supplied root) plus optional `reference_doc`.
- **Always-on Stage-1 chat handoff (UI branch)**: after writing `recommendations.stage1.json` (with `template_options`) and starting the daemon, immediately post the live URL + a compact localized summary of Stage-1 settings and template mode (blank prose as "not specified") + one note that the user may confirm/revise in chat if the page did not open; only then run `--wait-only --wait-stage stage1`. Silence confirms nothing.
- **In-run UI → chat switch (or launch failure/timeout)**: interrupt any active wait, run `server.py <project_path> --shutdown`, re-check persisted receipts once (`result.json` + matching `template_selection.json` for Stage 1; `result.json` for Stage 2; unsubmitted drafts do not count), then finish remaining stages in chat without relaunching.

## 2. `recommendations.stage1.json`

Write before reading any template spec or prototype (`generate-pptx.md` Step 4). All seven prose values and `reference_doc.value` may be blank (seed only facts present in user input/sources — never invent unstated prose); `primary_language` is canonical BCP-47 (rejects `und` and bare `zh`); `lang` is UI language only; embed `template_options` (`generate-pptx.md` Step 3); never add a `primary_job` field.

```json
{
  "stage": "stage1",
  "lang": "zh",
  "primary_language": "zh-CN",
  "recommend": { "canvas": "ppt169" },
  "audience": { "value": "" },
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
    "lang": "zh",
    "default_mode": "free_design",
    "explicit_workspace_roots": []
  }
}
```

## 3. `recommendations.stage2.json`

Write only after Stage 1, verified template installation (if `templates`), and reading any Stage-1 `reference_doc` once; copy `selection_sha256` from the server-written selection without editing Stage 1.

**Non-binding suggestions** — Omit `design_directions`. Read the three catalog `_index.md` files without preloading leaves or bundling directions. Open dimensions stay **Unrestricted** until adopted or customized. Browsing never locks a field. Tailor optional `suggestions` to the material and target surface ([`surface-archetypes.md`](./surface-archetypes.md) §1 for non-slide/custom/cross-format runs).

- Give 3 distinct `color` suggestions per [`plan-core.md`](./plan-core.md) §6.1, varying color relationships or ground lightness. Each has `name`, `note` and a `palette` with HEX values for exactly `background`, `secondary_bg`, `primary`, `accent`, `secondary_accent` and `body_text`.
- Give 3 font pairings (`typography`), up to 3 preset IDs each for `visual_style`, `image_strategy`, `mode` and `icons`, plus hints for `page_count`, `delivery_purpose` and `image_usage`.

Initialize top-level proactive booleans by surface and genre per [`animations.md`](./animations.md) (`true / false / false` transition-only on dense reading/reporting decks, `true / true / false` on other slide decks, `false / false / false` on static print/cards/covers/standees, `false / true / false` on silent auto-running LED).

Required/standard fields: boolean `refine_spec.value` (`false` default), `outline_mode.value` (`unrestricted` default; lock `outline_mode: { "value": "planned", "locked": true }` for `structured`/`mirror` templates, Beautify 1:1, or pre-SVG video narration), `design_spec_depth.value` (`brief` default; `unrestricted + complete` rejected; `refine_spec: true` requires `planned + complete`), `recommend.delivery_purpose` (`unrestricted` default, or `presentation`/`balanced`/`text`), `page_count.value` (`unrestricted` default, or explicit count/range), `recommend.image_usage` (`["unrestricted"]` default, or explicit subset of `ai`/`web`/`provided`/`placeholder`, or exclusive `["none"]`), optional `recommend.image_ai_path` (`auto` default when `unrestricted` or `ai` is active), optional `suggestions`, optional `custom_requirements.value`, `image_notes.value`, and the three proactive booleans (`true / true / false`). Add `template_application.value` only in templates mode (never write `template_reuse_scope` or `template_adherence`). Pre-populate visual fields (`color`, `typography`, `icons`, `visual_style`, `mode`, `image_strategy`) **only** when fixed by an installed template, Stage-1 `reference_doc`, or explicit user instructions.

```json
{
  "stage": "stage2",
  "lang": "zh",
  "selection_sha256": "<copied from confirm_ui/template_selection.json>",
  "recommend": {
    "delivery_purpose": "unrestricted",
    "image_usage": ["unrestricted"],
    "image_ai_path": "auto"
  },
  "page_count": { "value": "unrestricted" },
  "suggestions": {
    "typography": [
      { "name": "Modern Crisp", "note": "Clean CJK + lining numerals", "title_font": "Microsoft YaHei", "body_font": "DengXian" }
    ],
    "image_strategy": ["vector-illustration", "editorial", "blueprint"],
    "mode": ["pyramid", "briefing"],
    "icons": ["tabler-outline", "phosphor-duotone"],
    "page_count": "10-12",
    "delivery_purpose": "balanced",
    "image_usage": ["provided", "web"]
  },
  "custom_requirements": { "value": "" },
  "image_notes": { "value": "" },
  "proactive_speaker_notes": { "value": true },
  "proactive_custom_animations": { "value": true },
  "proactive_narration_audio": { "value": false },
  "refine_spec": { "value": false },
  "outline_mode": { "value": "unrestricted" },
  "design_spec_depth": { "value": "brief" }
}
```

## 4. `result.json`

Read once by Generate Step 4 on `stage: final`, `status: confirmed` and retained through `design_spec.md` authoring. Contains Stage-1 prose, `reference_doc`, `primary_language`, `canvas`, `page_count`, `custom_requirements`, `design_direction_mode` (`"unrestricted"` by default), `restricted_fields` / `unrestricted_fields`, `delivery_purpose`, `image_usage` (`["unrestricted"]` or explicit source list), `image_notes`, conditional `image_ai_path`, the three flat proactive booleans (legacy omission → `true/true/false`), `refine_spec`, `outline_mode` (legacy omission → `planned`), and `design_spec_depth` (legacy omission → `complete`), bound by `stage1_sha256` and `selection_sha256`. Root/kind choices live in `template_selection.json`.

Only dimensions explicitly restricted or customized by the user, `reference_doc`, or template enter `restricted_fields` and compile into locked anchors; untouched dimensions stay in `unrestricted_fields` and are written as non-binding `(Reference)` sections skipped by `compile-lock`.
