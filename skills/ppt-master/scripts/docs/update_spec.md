# update_spec.py

Use this command for a deck-wide HEX substitution or a universal font change.
In a current Guided project, `design_spec.md` owns the constraints. The tool
checks the existing projection, edits the declared §III color or §IV family
fields in memory, and compiles a fresh `spec_lock.md`. It stages both files
with the edited SVGs and rolls back published changes if a replacement fails.
If the lock contains `## project`, restore a missing `design_spec.md` before
running the command. Older standalone locks without that section retain
direct lock updates.

## Usage

```bash
python3 skills/ppt-master/scripts/update_spec.py <project_path> <section>.<key>=<value> [--dry-run]
```

Pass one change per invocation. A bare key selects `colors.<key>`.
Use `--dry-run` to inspect the proposed changes without writing files.

## Examples

```bash
# swap the primary color deck-wide (bare key → colors.primary)
python3 skills/ppt-master/scripts/update_spec.py projects/acme_ppt169_20260301 primary=#0066AA

# explicit section.key form
python3 skills/ppt-master/scripts/update_spec.py projects/acme_ppt169_20260301 colors.accent=#FF6B35

# change the deck-wide font family
python3 skills/ppt-master/scripts/update_spec.py projects/acme_ppt169_20260301 \
  'typography.font_family=Arial, "Microsoft YaHei", sans-serif'
```

## Supported changes

- `colors.*` replaces matching HEX literals throughout `svg_output/*.svg`,
  case-insensitively. Check for other roles sharing the same literal, derived
  tints, chart colors and descriptions that mention the original palette.
- `typography.font_family` changes each existing family constraint and every
  SVG `font-family` attribute to the same font stack. The tool preserves the
  attribute quotes where possible.
- For an unrestricted role, first declare the intended constraint in
  `design_spec.md` under §III Color Scheme or §IV Typography System.
  Review any changed requirements, run `project_manager.py compile-lock` and
  `project_manager.py validate`, then re-author the affected pages. Use this
  same process for role-specific fonts, sizes, icons, images and canvas changes.
- Quick Mode projects without a lock can revise their authoring files directly.

## Rebuild and delivery

The command refreshes affected native Chart/Table fallback signatures and
publishes the SVGs, specification changes and `validation/svg_slide_hashes.json`
in one transaction. It updates a page hash only when the command rewrites
that page and its original bytes match the recorded hash. Untracked pages,
external edits and unchanged pages keep their previous protection. A dry run
leaves all files untouched.

Before rebuilding, synchronize `scripts/build_slides.py`, `deck_common.py` (shared constants), and any `slides_*.py` or `slide_NN.py` modules with the new values. You can rebuild matching pages
normally. If `svg_slide.py` reports an external edit, review the differences
and reconcile the authoring source first.
After hand-editing a native fallback, use
`stamp_native_fallbacks.py <project_path>/svg_output --write` to refresh its baseline.

Run `project_manager.py quick-verify <project_path> --json`.
If `preview_status` is `passed`, inspect the contact sheet once.
Make at most one round of visual repairs and rerun verification after changes.
Publish a passing draft with `svg_to_pptx.py <project_path> --publish-draft`.
See the [recommended pipeline](svg-pipeline.md#recommended-pipeline).

### Note on first `font-family` update

The script writes the `spec_lock.md` value verbatim into every SVG's `font-family` attribute. If the Executor generated SVGs with quote-flattened font names (e.g. `font-family="Microsoft YaHei, Arial, sans-serif"`) while `spec_lock.md` holds the quoted form (`"Microsoft YaHei", Arial, sans-serif`), the **first** substitution will normalize every SVG to match the `spec_lock.md` literal (e.g. `font-family='"Microsoft YaHei", Arial, sans-serif'`). The two forms are semantically equivalent (CSS and DrawingML parse them identically), but the normalization produces byte-level diffs across every SVG that contains text. Subsequent updates only touch files where the value actually changes.
