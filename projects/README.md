# User Project Workspace

This directory is used for storing in-progress projects.

## Create a New Project

```bash
# Quick Mode (default for Generate PPTX) defers the canvas to authoring here.
python3 skills/ppt-master/scripts/project_manager.py init my_project --quick-generate
# Guided Mode with an exact registered canvas
python3 skills/ppt-master/scripts/project_manager.py init my_widescreen --format ppt169
```

Pass `--format` only when the canvas exactly matches a registered format. If it
is omitted, Quick Mode uses the first SVG to establish the canvas.
Guided Mode records it in `design_spec.md` and compiles `spec_lock.md` from that file.

## Directory Structure

A typical project usually contains the following:

```
project_name[_registered_format]_YYYYMMDD/
├── README.md                     # Guided Mode project overview
├── design_spec.md                # Guided Mode design decisions
├── spec_lock.md                  # Compiled from design_spec.md in Guided Mode
├── sources/
│   ├── Raw files / URL archives / Converted Markdown
│   └── *_files/                  # Markdown companion resource directory (e.g., images)
├── images/                       # Image assets used by the project
├── analysis/                     # Extracted source facts (PPTX intake bundle, image_analysis.csv)
├── notes/
│   ├── 01_xxx.md
│   ├── 02_xxx.md
│   └── total.md
├── svg_output/
│   ├── 01_xxx.svg
│   └── ...
├── svg_final/                    # Guided Mode previews
│   ├── 01_xxx.svg
│   └── ...
├── templates/                    # Project-level templates (if any)
└── exports/
    └── *.pptx                    # Native DrawingML deliverables
```

The optional format token appears only when `init` receives `--format`.

Projects can remain at different stages and do not necessarily have all artifacts at once. For example:

- Only `sources/` archiving and the Design Specification & Content Outline (design_spec) are complete
- `svg_output/` has been generated, but post-processing has not yet been executed
- `svg_final/` is a self-contained visual preview, and `exports/*.pptx` is complete

## Notes

- Contents under this directory are excluded by `.gitignore`
- `svg_final/` may be opened directly or inserted manually as an SVG image; PowerPoint's manual Convert to Shape behavior is not supported
- Completed projects can be published through the [PPT Master examples repository](https://github.com/hugohe3/ppt-master-examples)
- Files outside the workspace are copied by default; files within the workspace are moved directly to the project's `sources/`
