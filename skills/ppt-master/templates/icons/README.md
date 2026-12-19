# SVG Icon Library

**12,027 SVG icons** across five libraries. Default Strategist or the Quick main agent chooses at most one primary stylistic library; `simple-icons` (real brand logos) may be prepared alongside it or alone and is never a Confirm UI choice. Licenses and notices: [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md).

| Library | Style & Weight | Count | viewBox | Prefix |
|---|---|---:|---|---|
| `chunk-filled` | Heavy solid 16px silhouettes | 641 | `0 0 16 16` | `chunk-filled/` |
| `tabler-filled` | Medium rounded solid bezier forms | 1,055 | `0 0 24 24` | `tabler-filled/` |
| `tabler-outline` | Light stroke line art (default `stroke-width` 2; best on screen) | 5,138 | `0 0 24 24` | `tabler-outline/` |
| `phosphor-duotone` | Medium layered full + 20% backplate | 1,518 | `0 0 256 256` | `phosphor-duotone/` |
| `simple-icons` | Single-color **brand logos** (colored via `fill`) | 3,675 | `0 0 24 24` | `simple-icons/` |

## Syncing into `<project>/icons/`

Sync chosen icons before SVG authoring (preview, checker, and export resolve only `<project>/icons/`):

```bash
python3 skills/ppt-master/scripts/icon_sync.py <project_path> tabler-outline/home tabler-outline/bulb simple-icons/github
```

Missing names or mixing the four stylistic libraries exit non-zero (`simple-icons` may coexist).
- **Custom icons & reusable vector diagrams**: place project `.svg` drawings in `<project>/icons/custom/` (or another custom namespace) and reference `data-icon="custom/<name>"`. `custom/` coexists freely with any chosen primary stylistic library without triggering a mixed-library error. Mark `data-icon-style="preserve-color"` on either the custom `<svg>` root or the `<use>` placement so `<use fill>` is not required and per-element strokes/fills plus arbitrary non-square `viewBox` proportions export intact as native editable shapes (preserving grouping for multi-element drawings; single-shape drawings without description or animation flatten cleanly); pass matching `width`/`height`, one dimension alone (scales proportionally), or `size="..."` (scales the longest edge), and keep `clip-path` off its groups. Reserve `icons/custom/` for reusable project marks or multi-slide schematic diagrams — never to fabricate a missing bundled icon lookup.
- **Imported vectors**: `create-template` reserves `icons/imported/` (`data-icon="imported/<name>"`); never duplicate under `templates/`.

## Authoring Syntax

```xml
<use data-icon="chunk-filled/home" x="100" y="200" width="48" height="48" fill="#0076A8"/>
<use data-icon="phosphor-duotone/house" x="100" y="200" width="48" height="48" fill="#0076A8"/>
<use data-icon="simple-icons/github" x="100" y="200" width="48" height="48" fill="#181717"/>
<use data-icon="custom/arch_section" x="100" y="170" width="600" height="200" data-icon-style="preserve-color"/>
```

Always write complete case-sensitive `library/name` (bundled names are lowercase; bare names or unsynced paths fail). Typical size: 32–48 px on a 1280-wide canvas (scale with width). `finalize_svg.py` embeds placeholders automatically.

## Searching and Style Rules

Search the chosen library (or `simple-icons` for brands) by filename, Tabler `category`/`tags`, or Simple Icons `<title>`. For multiple concepts use one `search-batch` call per library. Never loop over `search` in the shell.

```bash
python3 skills/ppt-master/scripts/icon_sync.py search-batch --library tabler-outline idea growth "arrow up"
python3 skills/ppt-master/scripts/icon_sync.py search idea --library tabler-outline --limit 15
python3 skills/ppt-master/scripts/icon_sync.py search github --library simple-icons
```

`search` joins keywords into one query. `search-batch` ranks each argument independently or reads a JSON string array via `--input FILE` (`-` for stdin). Its JSON `results` map lists up to `--limit` matches per concept (default 4) with `id` and `score` (5 = exact name, 1 = partial metadata match). A miss returns `[]`.

- **Hard rule — prefer drawable objects when keywords miss**: try concrete object nouns as search examples (for instance `bulb`, `target`, `alert`, `chart`), while `tabler-outline` / `tabler-filled` also match upstream Tabler concept `tags` (such as `idea` or `growth`, though tag coverage differs between outline and filled sets). Basenames are library-specific (`alert-*` in tabler vs `warning-*` in phosphor; `arrow-trend-*` in chunk vs `trending-*` in tabler). Never load a full index or switch stylistic libraries on a miss; re-pick inside the chosen library or let another carrier carry the concept.
- **No default library**: pick from the deck's visual weight. **At most one primary stylistic library per selection** (this governs catalog selection, not combining existing project files under `icons/`). **`simple-icons`** is solely for real company/product/service marks, never generic decoration.
