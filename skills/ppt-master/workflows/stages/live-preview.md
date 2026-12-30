---
description: Main-pipeline editor stage for starting live preview and applying submitted annotations.
---

# Live Preview Stage

> (1) Start/reopen the browser SVG editor when none is running; (2) apply submitted annotations or re-export browser direct edits after export (Quick or Guided Mode, outside Image to PPTX & Edit Native). Pre-P01 auto-startup (`server.py <project_path> --live --daemon`) runs by default on local interactive Generate runs and reports its actual URL — skip on headless/automated/unforwarded-remote hosts unless explicitly requested (use `--no-browser` when requested remotely) or disabled; failures are non-blocking. Details: [`svg_editor.md`](../../scripts/docs/svg_editor.md).

## When to Run

- **Step 1** — no preview service is running and the user wants to inspect or click elements (fresh chat or after **Exit preview**).
- **Step 2** — the deck has an exported PPTX and the user asks (in any language) to re-export saved direct edits or apply staged annotations (e.g. quoting `Changes saved to svg_output...`, `re-export`, or `apply my annotations`).

**When not to run**: already running → give URL; chat edit ("change page 3 title") → [`executor-base.md`](../../references/executor-base.md) §3; full regeneration → main workflow; no export yet → finish main pipeline first.

---

## Step 1: Start / reopen the editor

```bash
python3 ${SKILL_DIR}/scripts/svg_editor/server.py <project_path> --daemon
```

Plain mode, no `--live` (reserved for pre-P01 authoring). Launch immediately — the user already asked. Report the actual URL from launch output or `live_preview/lock.json` (never infer `6060`; add `--no-browser` and port forwarding on remote hosts), and tell the user briefly in their chat language:

- the editor URL;
- **Direct edit** (wording, color, geometry, attributes): select an element, adjust right-panel controls (`Ctrl+Z` undoes latest edit on the page), click **Apply changes**, then ask in chat to re-export ("re-export" / "重新导出");
- **Annotate** (changes needing AI/re-layout): select an element → write instruction → **Add annotation** → **Apply changes** → return to chat and say `apply my annotations`;
- or describe edits directly in chat.

---

## Step 2: Apply submitted annotations or re-export direct edits

🚧 **GATE**: `<project_path>/exports/` contains at least one `*.pptx`; otherwise tell the user to finish the main pipeline first.

1. Run `python3 ${SKILL_DIR}/scripts/check_annotations.py <project_path>` (or `--context --json` for target XML, `shared_defs`, siblings, and `animations.json` refs) to list pending annotations:
   - **Direct-edit re-export** (user asked to re-export saved edits and no annotations are pending): treat edited pages as hand-finished XML per `executor-base.md` §3 and jump to step 3.
   - **Annotations requested but none pending**: inform the user and stop.
2. Ensure `live_preview/scope_snapshot.json` is fresh (`check_annotations.py <project_path> --snapshot` if not just written by **Apply changes**). Edit each targeted element in `<project_path>/svg_output/<file>` per `executor-base.md` §3 (clone any `shared_defs` ID rather than mutating it in place), clear `data-edit-target` / `data-edit-annotation`, and append an `annotation_applied` JSONL record (`ts`, `file`, `element_id`, original text) to `<project_path>/live_preview/annotations.jsonl`. Run `check_annotations.py <project_path> --verify` (`--allow-additions` if adding siblings; `--rollback` to restore).
3. Complete the active route's post-delivery revision gate — [`quick-generate.md`](../profiles/quick-generate.md) §4.7 (passing `--with-notes`/`--with-animations` when enabled), [`generate-pptx.md`](../generate-pptx.md) Revision Round, and [`beautify-pptx.md`](../profiles/beautify-pptx.md) §7 (`beautify_inventory.py --verify` before `--publish-draft`) — including preview inspection of revised pages.
4. Confirm edits/annotations applied, new PPTX published, preview still running (refresh if stale).
5. More edits → repeat from 1; "done" / "stop preview" → `python3 ${SKILL_DIR}/scripts/svg_editor/server.py <project_path> --shutdown`.
