# Legacy Chart Recall Compatibility

`chart_recall.py` keeps bare keys for existing callers and delegates to
`visualization_recall.py` using the same live Chart/Table registries.

**Breaking change for callers that read `candidate["path"]`**. In the default
JSON, `visualization-generator` candidates omit `path`. Check for `generator`
first and route by `generator.tool` using `generator.type` or `generator.kind`.
Only SVG candidates have a `path`. The first example returns a generated
`line_chart` whose schema is available from `data_visual_svg.py describe line_chart`.

```bash
python3 skills/ppt-master/scripts/chart_recall.py recall \
  --page P03 \
  --tag "time series" \
  --tag "three metrics" \
  --tag "direction over time"
python3 skills/ppt-master/scripts/chart_recall.py validate process_flow
```

The validation example intentionally uses the legacy bare Structure intent `process_flow`;
the shared resolver recognizes it as a Structure intent without an SVG path.
The wrapper retains the original string in its historical `valid` list and adds
a `resolved` item with `family`, `key`, and `kind`; a Structure intent omits
`reference` and `path`. New projects describe qualitative relationships in
§IX for planned outlines in Advanced Mode or in active context otherwise
(including Standard Mode). They omit the legacy Structure catalog key.

Do not use this wrapper in new planning prompts. See
[`visualization-recall.md`](./visualization-recall.md) for the canonical
`family/key` workflow and `page_visualizations` contract.
