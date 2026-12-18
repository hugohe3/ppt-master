> See [`executor-base.md`](./executor-base.md) for page authoring and the Chart/Table branches for information-model construction.

# Executor Visualization Reference Branch

Executor authority for resolving and adapting one page-local Chart/Table `family/key` reference.

**Trigger** — Default `spec_lock.md page_visualizations` or legacy `page_charts` maps the current page, or Quick selected a canonical reference in active context.

---

## 1. Canonical Reference Resolution

| Canonical reference | Construction authority |
|---|---|
| `chart/<key>` | [`executor-chart.md`](./executor-chart.md) |
| `table/<key>` | [`executor-table.md`](./executor-table.md) |

| Active profile | Resolve from |
|---|---|
| Default Generate | The current `P<NN>: family/key` row in retained `spec_lock.md page_visualizations`, then that page's `Page \| Family \| Template \| Usage` row in Design Spec §VII; a legacy `page_charts` row and its §VII Usage only when the canonical row is absent |
| Quick Generate | The canonical `family/key` and page-local purpose already selected in active context before SVG authoring |

**Mandatory** — Resolve through `visualization_recall.py validate`. Add `--legacy-bare` only for a value read from legacy `page_charts`. Never guess a family or build a path from the key.

```bash
python3 "${SKILL_DIR}/scripts/visualization_recall.py" validate <family/key>
python3 "${SKILL_DIR}/scripts/visualization_recall.py" validate --legacy-bare <legacy-key>
```

**Hard rule** — Resolve at most one primary catalog reference per page for the dominant Chart/Table structure. Author secondary objects from their content through the applicable branch without another reference, keeping their §IX or Quick object keys for native and verification contracts. New `page_visualizations` and Quick selections accept only canonical `chart/<key>` or `table/<key>`. Stop for upstream correction on unresolved or ambiguous keys or duplicate canonical and legacy rows for one page, even if both resolve identically.

| Returned `kind` | Action |
|---|---|
| `visualization-svg` | Use the canonical `reference`. Read its `path` once before first use and reuse until the file changes. |
| `visualization-generator` | Follow `generator.tool` in [`executor-base.md`](./executor-base.md) Page Expression Core. For `data_visual_svg.py`, use `describe <type>` with `generator.type`, then `batch --input -` for multiple charts/tables (or `render --input -` / inline `expand` for one). For `chart/word_cloud`, use `diagram_fragment_svg.py describe wordcloud` and `batch`/`render` with `kind:"wordcloud"`. |
| `legacy-structure-intent` | Recover the retired bare key's relationship from §IX. Apply [`executor-structure.md`](./executor-structure.md) when topology is yes, or return upstream if §IX lacks meaning. |

Do not reopen indexes or scan family directories during realization.

---

## 2. Flexible Page-local Adaptation

**Hard rule** — Treat the selection as a flexible page-local construction reference. The §IX page block or Quick page decision plus authoritative content owns the final information structure. A reference locks no visualization type, geometry, styling, or native replacement.

| Preserve | Adapt freely |
|---|---|
| Authoritative labels, values, units, statuses, sources, relationships, hierarchy, and explanatory content | Dimensions, spacing, axes, grouping, orientation, density, and exact primitive/preset composition |
| Selected Usage and valid information encoding | Borrow, recombine, simplify, extend, or depart when another realization preserves the information more faithfully |
| Complete page content obligations | Palette, typography, container treatment, effects, background, and page chrome from project authorities |

**Forbidden — preview substitution**: copying sample labels/data as content; omitting authoritative content to fit lighter preview density; spreading one page's reference to another page without its own mapping.

The namespace selects a registry and construction authority only; it asserts no native readiness and mirrors no source PowerPoint object type — an imported table used to place duration-driven bars remains Chart semantics. Native eligibility is an independent per-object decision owned by [`native-data-interface.md`](./native-data-interface.md).
