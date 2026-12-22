# Visualization Candidate Recall

Both Generate modes read both complete vocabularies before planning.
They choose references under [`plan-core.md`](../../references/plan-core.md) §5.2
and run `visualization_recall.py validate` on their selections. The optional
`recall` command ranks candidates for diagnostic review.

| Family | Planning vocabulary | Machine registry used by the tool |
|---|---|---|
| Chart | [`chart-vocabulary.md`](../../templates/charts/chart-vocabulary.md) | [`charts_index.json`](../../templates/charts/charts_index.json) |
| Table | [`table-vocabulary.md`](../../templates/tables/table-vocabulary.md) | [`tables_index.json`](../../templates/tables/tables_index.json) |

Qualitative structure stays outside recall. Guided Mode records relationships
in §IX only for a planned outline. Otherwise, as in Quick Mode, resolve them
in context. Consult `executor-structure.md` when geometry carries the relationship.

## Optional recall diagnostics

Describe one page's data, relationships or business intent with 1–8 distinct
nonempty `--tag` values in Chinese, English or both. Matching normalizes
Unicode with NFKC and case folding, deduplicates equivalent tags and respects
Latin word boundaries while matching Chinese phrases within longer text.

```bash
python3 skills/ppt-master/scripts/visualization_recall.py recall \
  --page P03 \
  --tag "time series" \
  --tag "three metrics" \
  --tag "direction over time" \
  --limit 6
python3 skills/ppt-master/scripts/visualization_recall.py recall \
  --page P04 --tag "plans" --tag "pricing" --brief
```

Use `--family chart|table` to restrict the default `all` search. `--limit`
accepts 3–8 and defaults to 6. For compact output, `--brief` returns only
`confidence` and `candidates`, each candidate encoded as
`[reference, score, kind]`. It is mutually exclusive with `--semantic-fallback`.

The default JSON retains the complete diagnostic fields.

| Field | Contract |
|---|---|
| `page` | Input `P<NN>` page key |
| `family_filter` | Requested family or `all` |
| `semantic_tags` | Deduplicated input tags |
| `confidence` | Match strength and lead over the runner-up (`high`, `medium`, `low`, `none`) |
| `candidates` | Ranked references with family, key, summary, score, matched tags and either an SVG `path` or generator `kind` and `generator` metadata |
| `semantic_fallback` | Selected live catalogs, present only with `--semantic-fallback` |
| `no_template_match` | Explicit fallback; blocked at low/none until semantic fallback review |

The scorer combines bilingual intent terms with the registered key and Pick
clause. Generic labels such as `chart` and `table` supply no distinctive
evidence. Skip clauses can lower a score, excluding suggested alternative
keys from the penalty. A term found only in Skip cannot qualify a candidate. Compare
results against both vocabularies. At low or no confidence, rerun with
`--semantic-fallback` for a full catalog review before keeping a diagnostic
`no-template-match`. The final choice stays with the planning role.

## Validate selected references

Validate selected references before using them in Quick Mode or recording
them in the optional Design Spec §VII in Guided Mode.

```bash
python3 skills/ppt-master/scripts/visualization_recall.py validate \
  chart/line_chart table/record_table
```

Validation is read-only. Supply canonical `family/key` references for new
plans. The command checks identifiers independently of natural-language
matching. It exits `0` when all resolve uniquely and `1` for invalid references,
listing them in `invalid` alongside successful resolutions in `valid`.

| Resolution `kind` | Fields alongside `family` and `key` |
|---|---|
| `visualization-svg` | Canonical `reference` and existing SVG `path` |
| `visualization-generator` | Canonical `reference` and `generator` capability metadata, without an SVG path |
| `legacy-structure-intent` | No additional fields. Only retired bare Structure keys qualify. |

Of the 39 canonical references, 13 use the SVG default. Each generator entry
keeps its `summary` and omits `path`, even when an earlier SVG preview remains
on disk. For 22 charts and three tables, pass
`generator.type` to [`data_visual_svg.py describe`](./data-visual.md).
For `chart/word_cloud`, pass `generator.kind` (`wordcloud`) to
[`diagram_fragment_svg.py describe`](./diagram-fragment.md#wordcloud).
Validation returns this routing information without running either tool.

For existing `page_charts` mappings, opt into bare-key resolution explicitly.

```bash
python3 skills/ppt-master/scripts/visualization_recall.py validate \
  --legacy-bare pros_cons_chart
```

A Guided Mode `no-template-match` page appears in neither §VII nor
`page_visualizations`. Record its custom fallback in §IX when the outline is planned.

## Selection boundary

- Quick Mode keeps the selected reference and purpose in active context.
- Guided Mode records planned references as `Page | Family | Template | Usage`.
  `compile-lock` projects `family/key` into `page_visualizations`.
- Usage states one concise page-local purpose. A planned outline can add detail in §IX.
- Structure is a separate runtime information model, never a catalog candidate
  or `page_visualizations` entry.
- Keep `no-template-match`, empty tables, summaries, paths, generator metadata
  and runners-up out of planning artifacts.
- Follow [`executor-visualization.md`](../../references/executor-visualization.md)
  §§1–2 for resolution and page-local adaptation.

## Legacy compatibility

`chart_recall.py` uses the same scorer and live Chart/Table registries. It keeps
bare keys and exposes each validation result in `resolved`. In both CLIs, the
default `recall` JSON omits `path` for `visualization-generator` candidates.
Callers that assumed every candidate had a path must check for `generator`
first and use the tool routing above. Read `path` only for SVG candidates.
New prompts and automation use `visualization_recall.py`.

When `validate --legacy-bare` receives one of the 36 retired canonical Structure
bare keys, the shared resolver returns `kind=legacy-structure-intent`,
`family=structure`, and the original key without `path` or `reference`. This
compatibility result is a semantic hint for old `page_charts`, not a live catalog
entry, and never participates in recall.
