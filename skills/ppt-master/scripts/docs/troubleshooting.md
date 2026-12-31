# Troubleshooting

## Validation Failed

1. In Guided Mode, compile the approved Design Spec before validation.

```bash
python3 scripts/project_manager.py compile-lock <project_path>
python3 scripts/project_manager.py validate <project_path>
```

2. Fix missing files or invalid directories reported by the validator.
3. Re-run validation before post-processing or export.

## SVG Preview Looks Wrong

1. Check the file path and filename.
2. Confirm naming conventions are consistent.
3. To diagnose a standalone SVG preview, run the optional preview builder.

```bash
python3 scripts/finalize_svg.py <project_path>
python3 -m http.server --directory <project_path>/svg_final 8000
```

`svg_final/` is the visual-preview artifact and may be inserted into PowerPoint as an SVG picture. Fix authored content in `svg_output/`, then regenerate `svg_final/`; do not edit the derived preview as the source.

## Speaker Notes Do Not Split

In `notes/total.md`, give each SVG a matching heading such as `# Slide 1`
or `# 01_cover` and a non-empty body. Horizontal separators are optional.
To isolate a mapping error, run the splitter directly.

```bash
python3 scripts/total_md_split.py <project_path>
```

## PPT Export Quality Issues

Use the [recommended pipeline](svg-pipeline.md#recommended-pipeline) in either mode.

```bash
python3 scripts/project_manager.py quick-verify <project_path> --json
```

Resolve the reported `failed_step`. If `preview_status` is `passed`, inspect the
contact sheet once. Make at most one round of visual repairs in `svg_output/`
and rerun verification after changes. For a passing receipt, run
`python3 scripts/svg_to_pptx.py <project_path> --publish-draft`.
If preview generation was skipped, ignore stale renders and report any requested
PDF as blocked. Native export reads `svg_output/` directly.
The optional `svg_final/` preview and `-s final` override are diagnostic aids.

## Inserted SVG Does Not Convert Cleanly to Shapes

PowerPoint's manual Convert-to-Shape behavior is unsupported. `svg_final/` is supported only as a visual preview / SVG picture. Use the native PPTX generated from `svg_output/` when editable DrawingML shapes are required.

## Recorded Narration Missing

1. Generate audio after `total_md_split.py`, so filenames in `audio/` can match split `notes/*.md` files.
2. Export with the project-relative audio directory:

```bash
python3 scripts/notes_to_audio.py <project_path> --voice zh-CN-XiaoxiaoNeural
python3 scripts/svg_to_pptx.py <project_path> --recorded-narration audio
```

`--recorded-narration` prepares PowerPoint recorded timings and narrations. If it fails, check:
- every slide has a matching `m4a`, `mp3`, or `wav` file in `audio/`
- `ffprobe` is installed and can read each audio duration
- the deck is not using `--animation-trigger on-click`

Use `--narration-audio-dir audio` only when you intentionally want lower-level, partial audio embedding instead of PowerPoint recorded timings.

## Dependency Checklist

Verify the active interpreter before generating (`pip install -r requirements.txt` to install):

```bash
python3 skills/ppt-master/scripts/preflight.py --profile quick  # or --all
```

For [visual PDFs](./project.md#inspect-one-off-visual-references), add
`--require pdf-reference`. Use PyMuPDF for full analysis or `pdfinfo` and
`pdftoppm` for raster analysis. Content PDFs (`--source`) require PyMuPDF.

- **Core (Quick / Guided)**: `python-pptx`, `XlsxWriter`, `lxml`, `skia-pathops`, `uharfbuzz`, `Pillow`, `numpy`
- **Optional per task**: `flask` (browser preview/Confirm UI), `requests`/`beautifulsoup4`/`curl_cffi` (web), `PyMuPDF` (AGPL-3.0: PDF conversion, `--pdf` check, fallback preview without `pdftoppm`, see [`conversion.md`](./conversion.md)), Office/HTML/EPUB/Excel converters, `google-genai` (Gemini), `edge-tts` (narration; its `aiohttp` also serves OpenAI Realtime, see [`narration.md`](./narration.md#openai-realtime-narration))
