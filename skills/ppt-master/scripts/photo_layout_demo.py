#!/usr/bin/env python3
"""PPT Master - Photo Layout Demo

Publish an editable photo study or a linked gallery in a fresh Quick workspace.

Usage:
    python3 scripts/photo_layout_demo.py --layout LAYOUT [--count N] IMAGE [IMAGE ...]

Examples:
    python3 scripts/photo_layout_demo.py --layout fan a.jpg b.jpg c.jpg --title "Over the hills"
    python3 scripts/photo_layout_demo.py --layout wave --count 4 --gap 10 vista.jpg
    python3 scripts/photo_layout_demo.py --layout album --reorder print.jpg portrait.jpg landscape.jpg
    python3 scripts/photo_layout_demo.py --layout gallery --tour --label Dawn --label Night a.jpg b.jpg
    python3 scripts/photo_layout_demo.py --layout strip --mount stamp --gap 24 --label Bay --label Hill a.jpg b.jpg
    python3 scripts/photo_layout_demo.py --layout study --catalog shapes.json --page 21 --technique shadow a.jpg b.jpg
    python3 scripts/photo_layout_demo.py --layout study --catalog studio.regions.json --page 380 --auto-slots lake.jpg
    python3 scripts/photo_layout_demo.py --layout inspect --detail .3 .2 .1 .15 --circle panel.jpg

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
    parser.add_argument("--layout", required=True,
                        help="fan, wave, bow, wall, slant, fold, seam, mosaic, album, gallery, poster, "
                             "strip, steps, focus, inspect or study")
    parser.add_argument("--clip", help="Cut a shared outer contour such as arch, ellipse or roundRect across the array")
    parser.add_argument("--catalog", help="Study library filename or explicit JSON path")
    parser.add_argument("--page", type=int, help="Original page number in that catalog")
    parser.add_argument("--slot", type=int, action="append", help="Bind a source to picture-N, once per source")
    parser.add_argument("--auto-slots", action="store_true",
                        help="Bind the main study windows, sharing one source for a registered panorama")
    parser.add_argument("--text", nargs=3, action="append", metavar=("N", "SIZE", "COPY"),
                        help="Set text-N to editable copy at the specified size in slide units")
    parser.add_argument("--technique", action="append", help="Apply one named picture treatment from the study")
    parser.add_argument("--reorder", action="store_true",
                        help="Allow album, gallery, poster or --auto-slots to rearrange independent pictures")
    parser.add_argument("--count", type=int, help="Number of registered windows for one panorama")
    parser.add_argument("--detail", type=float, nargs=4, action="append", metavar=("X", "Y", "W", "H"),
                        help="Repeat for each inspect region, using fractions of one original")
    parser.add_argument("--label", action="append", help="One short caption per detail or window, in input order")
    parser.add_argument("--tour", action="store_true", help="Link the overview to an intact page per source and back")
    parser.add_argument("--circle", action="store_true", help="Place inspect details in circular frames")
    parser.add_argument("--guide", help="Color for inspect locators and leader lines, e.g. #D29A52")
    parser.add_argument("--gap", type=float, default=8, help="Window spacing in slide units")
    parser.add_argument("--border", help="Outline color following each window, e.g. #FFFFFF")
    parser.add_argument("--border-width", type=float, help="Outline width in slide units (default: 1)")
    parser.add_argument("--shadow", action="store_true", help="Add a soft outer shadow to each picture")
    parser.add_argument("--backing", help="Color of a matching paper mount that carries the shadow")
    parser.add_argument("--mount", choices=("print", "stamp"), help="Leave a paper margin on rectangular layouts")
    parser.add_argument("--source-inset", type=float, default=0,
                        help="Fraction to exclude at every source edge before fitting, e.g. 0.04")
    parser.add_argument("--bend", type=float, help="Shape fraction in (0, 1), where applicable")
    parser.add_argument("--inner-ratio", type=float, help="Fan inner span divided by outer span, e.g. 0.72")
    parser.add_argument("--center", type=float, nargs=2, action="append", metavar=("U", "V"),
                        help="Repeat for each mosaic site, using normalized coordinates")
    parser.add_argument("--focal", type=float, nargs=2, action="append", metavar=("X", "Y"),
                        help="Repeat for each source, using normalized cover offsets")
    parser.add_argument("--keep", type=float, nargs=4, action="append", metavar=("X", "Y", "W", "H"),
                        help="Protect a rectangle in source fractions for each independent cropped picture")
    parser.add_argument("--title", help="Short editable heading")
    parser.add_argument("--caption", help="Optional editable caption")
    parser.add_argument("--dir", type=Path, help="Parent of the new demo project (default: projects)")
    return parser


def _inspect(slide, args, source):
    from svg_slide import Rect

    whole, side = Rect(42, 42, 1196, 636).split_h(2, gap=36)
    view = slide.group("overview").photo_view(whole, source)
    if args.title or args.caption:
        legend = slide.group("legend")
        top = side.y
        if args.title:
            top = legend.text(side.x, top, side.w, args.title, size=48, weight="bold", color="#16344B") + 8
        if args.caption:
            top = legend.text(side.x, top, side.w, args.caption, size=23, color="#445561") + 8
        side = Rect(side.x, top + 12, side.w, side.bottom - top - 12)
    shadow = slide.drop_shadow() if args.shadow else None
    slots = side.split_v(len(args.detail), gap=args.gap)
    for i, (slot, region) in enumerate(zip(slots, args.detail)):
        group = slide.group(f"detail-{i + 1}")
        image = slot
        if args.label:
            image, label = (slot.split_h([2, 3], gap=24) if slot.w > 1.5 * slot.h
                            else slot.split_v([5, 1], gap=12))
            group.text_box(label, args.label[i], align="start" if image.x != label.x else "center",
                           size=26, weight="bold", color="#16344B")
        view.detail(group, image, tuple(region), circle=args.circle, guide=args.guide, filter=shadow,
                    backing=args.backing,
                    border=args.border, border_width=args.border_width or 1,
                    alt=args.label[i] if args.label else None)


def _study_plan(args):
    from composition_recall import (
        catalog_clips,
        catalog_picture_fit,
        catalog_picture_styles,
        catalog_regions,
        load_study,
        panorama_crops,
    )

    if not args.catalog or not args.page:
        raise ValueError("Supply --catalog and --page with --layout study")
    if (args.count is not None or args.center or args.bend is not None or args.source_inset
            or args.circle or args.detail or args.guide or args.title or args.caption or args.label):
        raise ValueError("Use --slot, --text and --technique for a study instead of array or legend options")
    if args.shadow and "shadow" in (args.technique or ()):
        raise ValueError("Choose --shadow or --technique shadow for the same pictures")
    catalog = load_study(args.catalog, cli=True)
    boxes = catalog_regions(catalog, args.page, (0, 0, 1280, 720))
    keys = [name for name in boxes if name.startswith("picture-")]
    names = [f"picture-{n}" for n in args.slot] if args.slot else keys
    sources = list(range(len(args.images)))
    crops = {}
    if args.auto_slots:
        from svg_to_pptx.drawingml.elements import _read_image_size

        if args.slot:
            raise ValueError("Choose --auto-slots or explicit --slot numbers")
        ratios = []
        for path in args.images:
            width, height = _read_image_size(path.read_bytes())
            if not width or not height:
                raise ValueError(f"Cannot determine image dimensions: {path}")
            ratios.append(width / height)
        row = next(row for row in catalog if row["page"] == args.page)
        plan = catalog_picture_fit(row, ratios, frame=(0, 0, 1280, 720), reorder=args.reorder)
        if plan is None:
            raise ValueError("Supply one image per main picture or repeat --slot for specific pictures")
        names = [f"picture-{i}" for i in plan["slots"]]
        if "picture_sources" in plan:
            sources = [i - 1 for i in plan["picture_sources"]]
        if plan.get("panorama"):
            if args.keep:
                raise ValueError("Use one --focal for a registered panorama instead of --keep")
            crops = panorama_crops({name: boxes[name] for name in names}, (ratios[0], 1),
                                   args.focal[0] if args.focal else None)
            sources = [0] * len(names)
    if len(set(names)) != len(names) or len(names) != len(sources) or set(names) - set(keys):
        raise ValueError(f"Supply one image per picture or one distinct --slot N per input. Available: {keys}")
    indices = dict(zip(names, sources, strict=True))
    clips = catalog_clips(catalog, args.page, boxes)
    styles = catalog_picture_styles(catalog, args.page, techniques=args.technique or ())
    layers = []
    for key in keys:
        if key in indices:
            if crops:
                styles.setdefault(key, {})["crop"] = crops[key]
            layers.append((key, indices[key], boxes[key], clips.get(key), styles.get(key, {})))
    for kind in args.technique or ():
        if not any(("opacity" in opts if kind == "picture-opacity" else
                    kind.replace("-", "_") in opts.get("effects", {})) for *_, opts in layers):
            raise ValueError(f"No matched {kind} on the selected pictures. Inspect --page and its picture options.")
    captions = {}
    for number, size, content in args.text or ():
        key = f"text-{int(number)}"
        size = float(size)
        if key not in boxes or key in captions or not content.strip() or not math.isfinite(size) or size <= 0:
            raise ValueError("Select a distinct text slot, positive size and nonempty copy with --text")
        captions[key] = (boxes[key], size, content)
    return layers, captions


def _compose(args, sources, project, study=None):
    from svg_slide import Slide

    slide = Slide(project_path=project, role="cover", bg="#10393D" if args.mount else "#F6F4EF")
    if study is not None:
        layers, captions = study
        shadow = slide.drop_shadow() if args.shadow else None
        for key, i, frame, clip, style in layers:
            target = slide.group(key, href=f"#slide-{i + 2}" if args.tour else None)
            focal = args.focal[i] if args.focal and "crop" not in style else None
            target.photo(*frame, sources[i], clip=clip, focal=focal,
                         keep=args.keep[i] if args.keep else None, backing=args.backing, filter=shadow,
                         border=args.border, border_width=args.border_width or 1, **style)
        for key, (frame, size, content) in captions.items():
            slide.group(key).text_box(frame, content, align="start", color="#16344B", size=size,
                                      weight="bold" if size >= 30 else "normal")
    elif args.layout == "inspect":
        _inspect(slide, args, sources[0])
    else:
        _array(slide, args, sources)
    slide.save(project / "svg_output/01_study.svg")
    if args.tour:
        for index, source in enumerate(sources):
            title = args.label[index] if args.label and len(sources) > 1 else args.title
            _original(project, source, title, index, len(sources))


def _original(project, source, title, index, count):
    """Show a whole original. The picture and the gallery glyph both return to the overview."""
    from svg_slide import Slide

    slide = Slide(project_path=project, bg="#F6F4EF")
    ink = "#10393D"
    slide.group("original", href="#slide-1").photo_view((42, 26, 1196, 580), source, alt=title)
    with slide.group("index", href="#slide-1") as g:
        g.rect(42, 628, 62, 62, fill=ink, rx=8)
        for x in (58, 75):
            for y in (644, 661):
                g.rect(x, y, 13, 13, fill="#F6F4EF")
    with slide.group("caption") as g:
        g.text_box((125, 631, 131, 56), f"{index + 1:02} / {count:02}", size=22, color=ink, align="start")
        if title:
            g.text_box((268, 625, 744, 68), title, size=32, color=ink, weight="bold")
    for key, change, x in (("previous", -1, 1134), ("next", 1, 1206)):
        target = index + change
        if 0 <= target < count:
            with slide.group(key, href=f"#slide-{target + 2}") as g:
                g.rect(x - 30, 629, 60, 60, rx=30, fill="#E1E9E5")
                g.path(f"M {x - 4 * change} 647 L {x + 7 * change} 659 L {x - 4 * change} 671",
                       stroke=ink, stroke_width=3)
    slide.save(project / f"svg_output/{index + 2:02}_original.svg")


def _array(slide, args, sources):
    text = slide.group("legend") if args.title or args.caption else None
    y = 677
    for value, size, face, color in (
        (args.caption, 22, "Microsoft YaHei", "#D4E6E4" if args.mount else "#415454"),
        (args.title, 52, "Georgia, Microsoft YaHei", "#FFFBF0" if args.mount else "#10393D"),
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
    options = dict(layout=args.layout, gap=args.gap, bend=args.bend, centers=centers, reorder=args.reorder,
                   inner_ratio=args.inner_ratio, mount=args.mount, clip=args.clip,
                   border=args.border, border_width=args.border_width or 1, backing=args.backing,
                   source_inset=args.source_inset,
                   filter=slide.drop_shadow() if args.shadow else None)
    if len(sources) == 1:
        options.update(count=args.count, focal=args.focal[0] if args.focal else None)
    else:
        options.update(focals=args.focal, keeps=args.keep)
    pictures = sources[0] if len(sources) == 1 else sources
    if args.label or args.tour:
        total = args.count if len(sources) == 1 else len(sources)
        names = [f"photo-{i + 1}" for i in range(total)]
        hrefs = [f"#slide-{i + 2 if len(sources) > 1 else 2}" for i in range(total)] if args.tour else None
        slide.photo_groups(42, 42, 1196, y - 42, pictures, ids=names,
                           hrefs=hrefs, alts=args.label, labels=args.label, label_size=22, **options)
    else:
        slide.group("pictures").photos(42, 42, 1196, y - 42, pictures, **options)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    require_skill_integrity()
    from project_management.cli import IMAGE_ASSET_SUFFIXES, ProjectManager

    try:
        study = None
        if args.mount and args.layout not in ("album", "gallery", "strip", "steps", "focus"):
            raise ValueError("Use --mount with album, gallery, strip, steps or focus")
        if args.tour and args.layout == "inspect":
            raise ValueError("Use --tour with an array or study. Inspect already includes the original.")
        if args.layout != "study" and (
                args.catalog or args.page is not None or args.slot or args.auto_slots or args.text or args.technique):
            raise ValueError("Use --layout study with --catalog, --page, --slot, --text or --technique")
        intact = args.layout in ("album", "gallery")
        if args.clip is not None and (intact or args.mount or args.layout in ("inspect", "study")):
            raise ValueError("Use --clip for a cropped array without paper margins")
        if args.layout == "poster" and len(args.images) < 2:
            raise ValueError("Poster needs at least two independent photos")
        if args.keep:
            if (args.focal or intact or args.layout == "inspect" or len(args.keep) != len(args.images)
                    or (len(args.images) < 2 and args.layout != "study")):
                raise ValueError("Supply --keep instead of --focal for each independent cropped picture")
            for x, y, w, h in args.keep:
                if not (0 <= x < x + w <= 1 and 0 <= y < y + h <= 1):
                    raise ValueError("Use --keep with a positive box within the source unit square")
        if args.reorder and not (intact or args.auto_slots or args.layout == "poster"):
            raise ValueError("Use --reorder only with album, gallery, poster or --auto-slots")
        if intact and (len(args.images) < 2 or args.focal or args.source_inset or args.center
                                       or args.bend is not None):
            raise ValueError("Album needs at least two intact pictures without focal, inset, bend or center options")
        if args.layout == "study":
            study = _study_plan(args)
        elif args.layout == "inspect":
            if len(args.images) != 1 or not args.detail:
                raise ValueError("Supply one image and at least one --detail X Y W H for inspect")
            if (args.count is not None or args.focal or args.center or args.source_inset
                    or args.bend is not None or args.inner_ratio is not None):
                raise ValueError("Inspect uses --detail on an intact original. Omit array and panorama options.")
            if args.label and len(args.label) != len(args.detail):
                raise ValueError("Supply one --label for each detail or omit all labels")
            for x, y, w, h in args.detail:
                if not (0 <= x < x + w <= 1 and 0 <= y < y + h <= 1):
                    raise ValueError("Supply --detail as positive regions within the unit square")
        elif args.detail or args.circle or args.guide:
            raise ValueError("Use --layout inspect for details, circles or guides")
        elif args.label and len(args.label) != (args.count if len(args.images) == 1 else len(args.images)):
            raise ValueError("Supply one --label per window, in input order")
        elif len(args.images) == 1:
            if args.count is None or args.count < 2:
                raise ValueError("Supply --count >= 2 to divide a single photograph")
        elif args.count is not None:
            raise ValueError("Omit --count when using independent photographs")
        if args.focal and len(args.focal) != len(args.images):
            raise ValueError("Supply one --focal X Y per input image")
        from svg_slide import _color

        if not math.isfinite(args.gap) or args.gap < 0:
            raise ValueError("Use a finite nonnegative --gap")
        for color in (args.border, args.backing, args.guide):
            if color is not None:
                _color(color)
        if not 0 <= args.source_inset < 0.5:
            raise ValueError("Use --source-inset in [0, 0.5)")
        if args.inner_ratio is not None and (args.layout != "fan" or not 0 < args.inner_ratio < 1):
            raise ValueError("Use --inner-ratio in (0, 1) only with --layout fan")
        if args.border_width is not None and (
            not (args.border or args.guide) or not math.isfinite(args.border_width) or args.border_width <= 0
        ):
            raise ValueError("Use --border or --guide with a positive finite --border-width")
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
        _compose(args, [staged[path] for path in originals], project, study)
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
