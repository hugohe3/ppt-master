# `svg_editor/server.py`

Browser SVG editor behind the [`live-preview`](../../workflows/stages/live-preview.md) stage and its optional `--live` mode. This page documents editor behavior, lifecycle, and remote access; the stage owns when to launch and how to apply annotations.

## Commands

```bash
python3 skills/ppt-master/scripts/svg_editor/server.py <project_path> --daemon              # plain mode (stage Step 1)
python3 skills/ppt-master/scripts/svg_editor/server.py <project_path> --live --daemon       # live updates during authoring
python3 skills/ppt-master/scripts/svg_editor/server.py <project_path> --daemon --no-browser # remote host
python3 skills/ppt-master/scripts/svg_editor/server.py <project_path> --shutdown
```

The launcher starts the server in the background, waits for `GET /api/health`, records pid + port in `<project_path>/live_preview/lock.json`, opens the browser when possible, and edits `<project_path>/svg_output/` in place.

## Lifecycle

- **Port**: without `--port`, the first free port from `6060`; `--port N` binds strictly and fails if unavailable. Read the actual URL from launch output or `live_preview/lock.json`; never assume `6060`.
- **Idle timeout**: plain mode `900s`, `--live` `7200s`; `--timeout <seconds>` overrides (`0` disables).
- **Single instance per project**: `live_preview/lock.json` is the discovery source for project-local consumers (including `visual_review.py`). A second launch reuses the live instance unless a different explicit `--port N` was requested, or a `--live` launch meets an existing plain-mode (`live=false`) server whose automatic slide polling is disabled — either mismatch fails and needs `--shutdown` first (plain mode may reuse a `--live` server). Stale locks (dead pid) are overwritten; legacy `<project_path>/.live_preview.lock` root locks are still detected when live. Launch logs distinguish browser-open requests from manual-open fallbacks.
- **Lock ownership**: reuse and CLI shutdown require `/api/health` to match the project path, `live_preview` service, and lock pid. A mismatch or unavailable health endpoint fails without opening the browser, sending shutdown, signaling the pid, or removing the lock. Inspect the project's lock, remove it only after confirming it is stale or copied, then retry.
- **Stop conditions**: **Exit preview** in the browser (the only UI action that stops Flask), a chat request to stop, the idle timeout, or an external kill. None of them discards unapplied work; see **Draft**.
- **Foreground mode (managed hosts / Windows Job sandboxes)**: omitting `--daemon` runs Flask in the foreground with the same lock, `--live`, `--port`, `--no-browser`, and `--timeout` flags. On Windows hosts that forbid Job breakaway and tear down per-command Jobs on exit, `--daemon` logs a breakaway warning and cannot outlive the launcher; start the foreground command (keeping `--live` for Step 6) as a host-managed background task and verify `GET /api/health` from a separate call.
- **Draft**: every staging change (annotation add/remove, direct edit, undo) rewrites `live_preview/draft.json` before it is acknowledged; the file is removed once nothing is left unapplied. The next start restores each page whose SVG still matches the digest recorded when staging began, and the UI reports the restored pages. A page whose SVG changed meanwhile is not replayed — its draft moves to `live_preview/draft_conflict_<timestamp>.json`, as does an unreadable draft. A failed draft write is reported in the UI; the change then lives in memory only.
- **Transient ids**: each element gets a temporary `_edit_N` id while running; on save annotated elements and local fragment targets keep their id. Existing gradient, clip, and `<use>` references remain valid even when their target ids match `_edit_N`.
- **Browser preview**: the server inlines `<use data-icon>` placeholders and serves `images/*`; the on-disk SVG is unchanged by preview. The sanitizer retains base64 PNG/JPEG/GIF/WebP data URIs on `image` and `feImage`; other data URIs, including SVG/HTML payloads and link targets, remain blocked.
- **Selection scope guard**: whenever **Apply changes** persists pending annotations, the server refreshes `live_preview/scope_snapshot.json` (original slide bytes, `source_sha256`, target IDs, and matching `animations.json` refs). Agents and scripts can inspect structured selection context (`check_annotations.py <project_path> --context --json` or `GET /api/scope/context`), capture a manual baseline (`--snapshot`), verify that edits stayed within annotated subtrees without mutating shared `<defs>` or breaking references (`--verify [--allow-additions]` or `POST /api/scope/verify`), and restore exact pre-edit bytes (`--rollback` or `POST /api/scope/rollback`, logged as `scope_rollback` in `live_preview/annotations.jsonl`).
- **Re-export** runs outside the editor. Applying direct changes updates `svg_output/`
  even when no annotations exist. Follow [`live-preview`](../../workflows/stages/live-preview.md)
  Step 2 (R34) so re-exports resolve pending annotations and preserve the active
  route's post-delivery revision gate (Quick Mode `--with-notes`/`--with-animations`,
  Guided Mode revision verification, or Beautify `beautify_inventory.py --verify`)
  and preview inspection before publishing with `svg_to_pptx.py --publish-draft`.

## Editing surface

- **UI**: four languages (Simplified Chinese, Traditional Chinese, English and Japanese), auto-detected from `navigator.language`, persisted in `localStorage`, switchable from the right panel. The right panel separates direct SVG edits from AI-needed annotations, with a pending-status strip for staged edits and pages with unsaved annotations. Slide navigation: first/prev/next/last buttons plus `←` / `→` / `Home` / `End`. Object shortcuts and slide navigation are suppressed in inputs, textareas, selects, and contenteditable elements, including the direct-edit inspector and annotation textarea.
- **Buttons**: `Add annotation` stages annotation text in memory; `Apply changes` writes staged direct edits plus annotation markers (`data-edit-target`, `data-edit-annotation`) to disk and keeps the service running; `Exit preview` stops Flask and keeps unapplied work in the draft.
- **Direct edit (no AI)**: single element = full inspector (geometry, safe text content, computed text styles for the selected text node or descendant text, raw attributes except protected fields such as `id`, UI `class`, event handlers, hrefs). `<g>` group = group-level surface, selected via `Alt/Option` + click or **Select parent group**. Multi-select = batch editor over top-level objects only: shared x/y plus `fill` / `stroke` / `opacity`; text style fields appear only when every selected object is `text` / `tspan`. Preview updates immediately; disk writes wait for **Apply changes**.
- **Drag to move**: press and drag an already-selected element (selection stays a separate click, so the background is never dragged by accident); the whole selection moves together. Pointer delta is mapped through each element's CTM, so moves track the cursor regardless of viewport scale or group transforms. Each release stages one direct edit per moved element; dragging on empty canvas is rubber-band selection; a failed stage rolls the canvas back.
- **Arrow-key nudge**: `↑ ↓ ← →` moves the selection 1px, `Shift + arrow` 10px (suppressed while typing); arrow keys navigate slides only when nothing is selected. Same staging/coalescing as drag.
- **Overlap picker**: right-click lists every selectable element under the pointer (top→bottom); hovering highlights, clicking selects, `Esc` or an outside click closes; with one element under the pointer, right-click selects it directly. Left-click selects the topmost.
- **Undo**: `Ctrl+Z` or **Undo** drops the last staged direct edit on the current slide (per-slide LIFO, this session). Consecutive edits to the same element and field set coalesce into one step keeping the original pre-edit value. Applied old→new history goes to `live_preview/edits.jsonl`; annotation save/update/remove history to `live_preview/annotations.jsonl`; un-applied staged edits live in memory plus `live_preview/draft.json`.
- **Unsaved-work guard**: staged edits and annotation changes stay unapplied until **Apply changes**; closing the tab triggers the browser's "leave site?" prompt while any are unapplied. **Apply changes** fails a page, keeping it staged, when an annotated element no longer exists, and the UI flags a submit that finds nothing pending on the server.

## Remote access

On a remote Linux host run with `--no-browser`, then with `<P>` from launch output or `live_preview/lock.json`: VS Code / Cursor Remote-SSH — forward `<P>` in the **PORTS** panel; Termius — a Local rule with Binding and Destination both `127.0.0.1:<P>`; plain SSH — `ssh -L <P>:127.0.0.1:<P> <user>@<host>`. Then open `http://localhost:<P>`.
