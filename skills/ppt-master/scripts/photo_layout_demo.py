#!/usr/bin/env python3
"""PPT Master - Photo Layout Demo

Publish a standalone one-slide study from local photographs in a fresh Quick workspace.

Usage:
    python3 scripts/photo_layout_demo.py --layout LAYOUT [--count N] IMAGE [IMAGE ...]

Examples:
    python3 scripts/photo_layout_demo.py --layout fan a.jpg b.jpg c.jpg --title "Over the hills"
    python3 scripts/photo_layout_demo.py --layout wave --count 4 --gap 10 vista.jpg

Dependencies:
    The standard PPT Master generation environment.
"""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from attribution_guard import require_skill_integrity  # noqa: E402
from console_encoding import configure_utf8_stdio  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    parser.add_argument("images", type=Path, nargs="+", help="Local images in reading order")
    parser.add_argument("--layout", required=True, help="fan, wave, bow, slant, fold, seam, mosaic, strip, steps or focus")
    parser.add_argument("--count", type=int, help="Number of registered windows for one panorama")
    parser.add_argument("--gap", type=float, default=8, help="Window spacing in slide units")
    parser.add_argument("--border", help="Outline color following each window, e.g. #FFFFFF")
    parser.add_argument("--border-width", type=float, help="Outline width in slide units (default: 1)")
    parser.add_argument("--shadow", action="store_true", help="Add a soft outer shadow to each picture")
    parser.add_argument("--backing", help="Color of a matching paper mount that carries the shadow")
    parser.add_argument("--source-inset", type=float, default=0,
                        help="Fraction to exclude at every source edge before fitting, e.g. 0.04")
    parser.add_argument("--bend", type=float, help="Shape fraction in (0, 1), where applicable")
    parser.add_argument("--inner-ratio", type=float, help="Fan inner span divided by outer span, e.g. 0.72")
    parser.add_argument("--center", type=float, nargs=2, action="append", metavar=("U", "V"),
                        help="Repeat for each mosaic site, using normalized coordinates")
    parser.add_argument("--focal", type=float, nargs=2, action="append", metavar=("X", "Y"),
                        help="Repeat for each source, using normalized cover offsets")
    parser.add_argument("--title", help="Short editable heading below the pictures")
    parser.add_argument("--caption", help="Optional editable caption")
    parser.add_argument("--dir", type=Path, help="Parent of the new demo project (default: projects)")
    return parser


def _compose(args, sources, project):
    from svg_slide import Slide

    slide = Slide(project_path=project, role="cover", bg="#F6F4EF")
    text = slide.group("legend") if args.title or args.caption else None
    y = 677
    for value, size, face, color in (
        (args.caption, 22, "Microsoft YaHei", "#415454"),
        (args.title, 52, "Georgia, Microsoft YaHei", "#10393D"),
    ):
        if value:
            height = slide.measure_text(value, 1136, size=size, font=face)["height"]
            y -= height
            if y < 300:
                raise ValueError("Shorten the title or caption to leave room for the photos")
            text.text(640, y, 1136, value, size=size, font=face, align="middle", color=color)
            y -= 16

    centers = args.center
    if args.layout == "mosaic" and centers is None:
        # Alternating offsets prevent collinear sites without a random seed.
        n = args.count if len(sources) == 1 else len(sources)
        cols = math.ceil(math.sqrt(n * 1.6))
        rows = math.ceil(n / cols)
        centers = [((i % cols + .5) / cols, (i // cols + (.37 if i % 2 else .63)) / rows)
                   for i in range(n)]
    options = dict(layout=args.layout, gap=args.gap, bend=args.bend, centers=centers,
                   inner_ratio=args.inner_ratio,
                   border=args.border, border_width=args.border_width or 1, backing=args.backing,
                   source_inset=args.source_inset,
                   filter=slide.drop_shadow() if args.shadow else None)
    if len(sources) == 1:
        options.update(count=args.count, focal=args.focal[0] if args.focal else None)
    else:
        options.update(focals=args.focal)
    slide.group("pictures").photos(42, 42, 1196, y - 42, sources[0] if len(sources) == 1 else sources, **options)
    slide.save(project / "svg_output/01_study.svg")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    require_skill_integrity()
    from project_management.cli import IMAGE_ASSET_SUFFIXES, ProjectManager

    try:
        if len(args.images) == 1:
            if args.count is None or args.count < 2:
                raise ValueError("Supply --count >= 2 to divide a single photograph")
        elif args.count is not None:
            raise ValueError("Omit --count when using independent photographs")
        if args.focal and len(args.focal) != len(args.images):
            raise ValueError("Supply one --focal X Y per input image")
        from svg_slide import _color

        for color in (args.border, args.backing):
            if color is not None:
                _color(color)
        if not 0 <= args.source_inset < 0.5:
            raise ValueError("Use --source-inset in [0, 0.5)")
        if args.inner_ratio is not None and (args.layout != "fan" or not 0 < args.inner_ratio < 1):
            raise ValueError("Use --inner-ratio in (0, 1) only with --layout fan")
        if args.border_width is not None and (
            not args.border or not math.isfinite(args.border_width) or args.border_width <= 0
        ):
            raise ValueError("Use --border with a positive finite --border-width")
        originals = [path.resolve(strict=True) for path in args.images]
        for path in originals:
            if not path.is_file() or path.suffix.lower() not in IMAGE_ASSET_SUFFIXES:
                raise ValueError(f"Supply a local image file instead of {path}")
        manager = ProjectManager(args.dir.resolve() if args.dir else None)
        name = "photo_study_" + datetime.now().strftime("%H%M%S_%f")
        project = Path(manager.init_project(name, "ppt169", quick_generate=True))
        unique = list(dict.fromkeys(originals))
        result = manager.import_sources(str(project), [str(path) for path in unique], copy=True)
        if result["skipped"] or len(result["images"]) != len(unique):
            raise ValueError(f"Check the input files and image import report: {result['skipped']}")
        staged = dict(zip(unique, result["images"]))
        _compose(args, [staged[path] for path in originals], project)
        subprocess.run([sys.executable, str(_SCRIPTS_DIR / "project_manager.py"), "quick-verify",
                        str(project), "--no-notes", "--no-animations"], check=True)
        subprocess.run([sys.executable, str(_SCRIPTS_DIR / "svg_to_pptx.py"), str(project),
                        "--publish-draft"], check=True)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Photo study failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
