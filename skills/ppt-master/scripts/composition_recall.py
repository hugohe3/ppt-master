#!/usr/bin/env python3
"""PPT Master - Composition Recall

Turn a communication job and its semantic units into editable regions and
material suggestions. No deck, image provider or reference file is required.

Usage:
    python3 scripts/composition_recall.py --job team --items 6

Examples:
    python3 scripts/composition_recall.py --job channels --items 2 --images 6
    python3 scripts/composition_recall.py --job timeline --items 5 --images 0

Dependencies:
    Local PPT Master authoring helpers for region geometry.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from console_encoding import configure_utf8_stdio  # noqa: E402

_STUDIES = _SCRIPTS.parent / "templates/local/compositions"

# Test a perceptual relationship before selecting a treatment. These prompts
# also work without a study library and when an entirely flat design fits.
_DESIGN_TESTS = {
    "overview": "At thumbnail size, do the headline and subject share a focal point? Check the actual light behind the letters.",
    "inspect": "Use one landmark to match the overview and zoom. Verify the count, position and target of each explanatory mark.",
    "collection": "Give the pictures a common edge or motif. Use the resulting negative space to carry the shared idea.",
    "compare": "Keep the comparison basis fixed. Check that the visible difference matches the claim, including at thumbnail size.",
    "channels": "Make each caption and its pictures read as one group by proximity or a shared ground. Leave more space between groups.",
    "features": "Keep callouts visually attached to their subject. Reduce the contrast of links before reducing label size.",
    "product": "Keep a consistent scale, light direction and contact plane across views. Make the defining detail easy to inspect.",
    "sequence": "Use a recurring visual cue to carry the eye between changes. Check that the order survives removal of numbering.",
    "device": "Separate the housing from the screen. Keep content crisp and put depth on the housing if it helps.",
    "proof": "Use overlap or perspective only for an overview. Show the proof itself front-on when it must be read.",
    "partners": "Balance optical weight across marks of different proportions. Preserve logo colors and clear space.",
    "team": "Equalize eye lines, head sizes and lighting. Check that framing does not invent rank.",
    "lead": "Give the lead a distinct silhouette. Keep supporting identities in a repeated rhythm with consistent caption placement.",
    "timeline": "Trace the sequence with one continuous contour or repeated marker. Separate event order from measured duration.",
    "process": "Carry a stage's visual identity from the step to its explanation. Check direction at every turn without relying on color.",
    "schedule": "Let alignment carry time and contrast carry exceptions. Keep decoration clear of the date scale.",
    "metrics": "Match series marks with the matching callouts. Check value, unit and comparison at projection size.",
    "geography": "Use the place outline for identity or a verified map for location. Keep the base quieter than the observation.",
    "review": "Give outcomes more weight than supporting detail. Repeat a clear visual link between a claim and its evidence.",
}


@dataclass(frozen=True)
class Recipe:
    layout: str
    material: str
    compose: str
    alternative: str


# Jobs describe the reader's task. A reference never fixes the subject or style.
RECIPES = {
    "overview": Recipe("field", "One scene with a recognizable subject and a quiet edge",
                       "Reserve the quiet side for the thesis. Follow a real edge or a sight line.",
                       "Use a single visual analogy or bespoke diagram if a literal scene is weak."),
    "inspect": Recipe("field", "One verified detail in its original context",
                      "Pair the overview with a same-source crop. Add a native locator at the actual detail.",
                      "Keep the complete original and transcribe critical text when detail is too small."),
    "collection": Recipe("band", "Peer views with compatible scale and focal points clear of cut edges",
                         "Try g.photos(*box, files, layout='fan', gap=14). A shared edge can unite peers. "
                         "Consider border='#FFFFFF', border_width=3, filter=s.drop_shadow(). "
                         "For separate entrances use s.photo_groups(*box, files, ids=names, layout='slant'). Each (group, frame) can carry its caption.",
                         "Use a single panorama across wave windows only if the source is one scene."),
    "compare": Recipe("columns", "Comparable angles and dimensions",
                      "Keep a common baseline. Align native metrics below their picture in the same column.",
                      "Use seam for two aligned views or an intact comparison matrix for fine print."),
    "channels": Recipe("rows", "Several pictures per group, with a common comparison question",
                       "Keep a shared caption and a strip of evidence per row. Preserve group boundaries.",
                       "If groups have unequal evidence, allocate each row separately."),
    "features": Recipe("crown", "A hero with a clear upper silhouette and short feature labels",
                       "Keep one subject below an arc of labels. Place optional arched text in its own frame.",
                       "Use columns beside the subject when descriptions grow."),
    "product": Recipe("stage", "An isolated product and two verified uses",
                      "Arrange contexts on either side, facing the product. Reserve a clear foreground.",
                      "Use an overview and detail for one available source."),
    "sequence": Recipe("cascade", "An ordered series whose last item merits emphasis",
                       "Increase scale along a rising arc, preserving the top edge for the conclusion.",
                       "Use equal frames if the items have the same weight."),
    "device": Recipe("exhibit", "Actual screens with intact navigation or document boundaries",
                     "Show the device context once. Keep each legible screen native and upright.",
                     "Isolate one screen and magnify the decisive interaction."),
    "proof": Recipe("exhibit", "Uncropped certificates, documents or awards",
                    "Balance around the center. Allow perspective or a short reflection only for an exhibition.",
                    "Align intact documents flat when readers need to verify them."),
    "partners": Recipe("matrix", "Exact marks grouped by the supplied relationship",
                       "Use fit='contain' with equal optical weight. Separate categories before balancing rows.",
                       "Give each line of business its own field with a real product as anchor."),
    "team": Recipe("matrix", "Comparable portraits or identity cues",
                   "Pair each identity with its role. Equal visual weight protects peer relationships.",
                   "Use lead only for a source-confirmed difference in roles."),
    "lead": Recipe("leader", "A confirmed lead with supporting members or examples",
                   "Give the lead a dedicated area. Keep each supporting name beside its evidence.",
                   "Use peers when hierarchy is uncertain."),
    "timeline": Recipe("track", "A clear path, landscape contour or recurring stage marker",
                       "Align milestones with their evidence. Draw a path through the anchors in reading order.",
                       "Use an independent line if the supplied scene doubles back. Distance need not imply duration."),
    "process": Recipe("columns", "A change of state or handoff visible at each step",
                      "Use s.diagram or a native sequence of labeled views. Bind connectors to the actual dependencies.",
                      "Use swimlanes where responsibility changes across teams."),
    "schedule": Recipe("field", "Verified dates, task durations and milestones",
                       "Use s.chart with gantt_chart. Keep task labels aligned with the time axis.",
                       "Without durations, use an ordered timeline instead of invented lengths."),
    "metrics": Recipe("field", "Comparable values, units and periods",
                      "Select a value-driven chart by relationship. Place the key inference beside it.",
                      "Use a native table for lookup and retain the comparison basis."),
    "geography": Recipe("field", "Verified places, locations or regional boundaries",
                        "Use geo_map.py with verified coordinates. Put detail views beside the map.",
                        "Use labeled groups without invented pins when locations are uncertain."),
    "review": Recipe("rows", "Outcome, evidence and a remaining question for each workstream",
                     "Compare each stated aim against evidence and consequences. Use editable labels.",
                     "For a decision, show alternatives, trade-offs and the actual ask."),
}


def _grid(box, count, gap):
    cols = min(count, max(1, round(math.sqrt(count * box.w / box.h))))
    rows = math.ceil(count / cols)
    result = []
    for row in box.split_v(rows, gap=gap):
        used = min(cols, count - len(result))
        result.extend(row.split_h(used, gap=gap))
    return result


def composition_regions(job: str, items: int, frame: tuple[float, float, float, float], *,
                        gap: float | None = None) -> dict:
    """Return regions in the supplied coordinates. Unit-square frames default to no gutter."""
    from svg_slide import Rect

    if job not in RECIPES or type(items) is not int or items < 1:
        raise ValueError("Choose a communication job and a positive number of semantic units")
    mode = RECIPES[job].layout
    box = Rect(*frame)
    x, y, w, h = box
    if gap is None:
        gap = 0 if x >= 0 and y >= 0 and box.right <= 1 and box.bottom <= 1 else 16
    if not math.isfinite(gap) or gap < 0:
        raise ValueError("Use nonnegative spacing in frame units")
    out = {}

    def place(role, rect):
        out[role] = tuple(round(v, 4) for v in rect)

    if mode == "field":
        main, side = box.split_h([7, 3], gap=gap)
        place("field", main)
        place("comment", side)
    elif mode == "band":
        field, text = box.split_v([4, 1], gap=gap)
        place("pictures", field)
        place("claim", text)
    elif mode in ("columns", "rows"):
        bands = box.split_h(items, gap=gap) if mode == "columns" else box.split_v(items, gap=gap)
        for i, band in enumerate(bands, 1):
            if mode == "columns":
                art, copy = band.split_v([3, 2], gap=gap)
            else:
                copy, art = band.split_h([1, 2], gap=gap)
            place(f"evidence-{i}", art)
            place(f"caption-{i}", copy)
    elif mode == "matrix":
        for i, cell in enumerate(_grid(box, items, gap), 1):
            place(f"peer-{i}", cell)
    elif mode == "leader":
        if items < 2:
            raise ValueError("Use overview for a single subject")
        lead, rest = box.split_h([4, 6], gap=gap)
        place("lead", lead)
        for i, row in enumerate(rest.split_v(items - 1, gap=gap), 1):
            place(f"support-{i}", row)
    elif mode == "stage":
        if items != 3:
            raise ValueError("A product stage requires a center and two contexts")
        left, center, right = box.split_h([3, 4, 3], gap=gap)
        place("left", left.split_v([4, 1])[0])
        place("right", right.split_v([4, 1])[0])
        place("hero", center.split_v([1, 3])[1])
    elif mode == "crown":
        place("hero", Rect(x + .24*w, y + .49*h, .52*w, .51*h))
        for i, strip in enumerate(box.split_h(items, gap=gap), 1):
            u = (i - 1) / max(1, items - 1) if items > 1 else .5
            place(f"feature-{i}", Rect(strip.x, y + .23*h*(2*u-1)**2, strip.w, h*.24))
    elif mode == "track":
        for i, strip in enumerate(box.split_h(items, gap=gap), 1):
            u = (i - 1) / max(1, items - 1)
            place(f"event-{i}", Rect(strip.x, y + .18*h*(1-math.sin(math.pi*u)), strip.w, h*.78))
    elif mode == "cascade":
        weights = [1 + .8*i / max(1, items - 1) for i in range(items)]
        for i, strip in enumerate(box.split_h(weights, gap=gap), 1):
            u = (i - 1) / max(1, items - 1)
            top = .38 * (1 - u)**2
            place(f"step-{i}", Rect(strip.x, y + h*top, strip.w, h*(.48 + .51*u**.5 - top*.3)))
    else:
        for i, strip in enumerate(box.split_h(items, gap=gap), 1):
            offset = abs(2*i-items-1) / max(1, items-1)
            place(f"exhibit-{i}", Rect(strip.x, y + h*.08*offset, strip.w, h*(.76 - .12*offset)))
    return out


def recommend(job: str, items: int, images: int | None = None) -> dict:
    """Return a compact creative direction even if the input document has no pictures."""
    if job not in RECIPES or type(items) is not int or items < 1:
        raise ValueError("Use a known job and a positive item count")
    if images is not None and (type(images) is not int or images < 0):
        raise ValueError("Use the available picture count or omit it")
    recipe = RECIPES[job]
    action = recipe.compose
    if job == "collection" and items == 1 and images in (None, 0, 1):
        action = "Use g.photo(*box, source) for one view. Keep the subject and headline together."
    elif job == "collection" and images == 1:
        action = ("For one continuous scene try g.photos(*box, source, layout='wave', count=4). "
                  "Check the horizon across seams. Source distinct views for independent subjects.")
    if job == "channels" and images and images % items == 0:
        action += f" Try {images // items} pictures per group only if that matches the evidence."
    if (job == "product" and items != 3) or (job == "lead" and items == 1):
        return recommend("inspect" if job == "product" else "overview", items, images)
    return dict(job=job, items=items, seek=recipe.material, compose=action, alternative=recipe.alternative,
                regions=recipe.layout, design_test=_DESIGN_TESTS[job])


def catalog_pages(pages: list[dict], labels: dict) -> list[dict]:
    """Associate curated semantic jobs with structural evidence, without copying source content."""
    if not isinstance(labels, dict) or labels.keys() - {str(p["page"]) for p in pages}:
        raise ValueError("Label only existing pages by number")
    result = []
    for entry in pages:
        page = entry["page"]
        label = labels.get(str(page))
        if label is None:
            continue
        if not isinstance(label, dict) or label.get("job") not in RECIPES:
            raise ValueError(f"Choose a known job for page {page}")
        items = label.get("items")
        if items is not None and (type(items) is not int or items < 1):
            raise ValueError(f"Supply a positive semantic item count for page {page} or omit it")
        result.append(dict(page=page, job=label["job"], items=items, images=entry["images"],
                           paragraphs=entry["text"], charts=entry["charts"], objects=entry["objects"]))
    return result


def _clearance(row, reserve):
    """Penalize pictures or data occupying requested copy space. Full backgrounds are reviewed separately."""
    if reserve is None:
        return 0
    if not row.get("regions"):
        return 1
    x, y, w, h = (1000*n for n in reserve)
    for role, u, v, a, b in row["regions"]:
        if role == "text" or (role == "picture" and a*b >= 980000):
            continue
        if x < u+a and u < x+w and y < v+b and v < y+h:
            return 2
    return 0


def _picture_windows(row):
    """Estimate photo capacity, excluding a page background and much smaller ornaments."""
    areas = [w*h for role, _, _, w, h in row.get("regions", ())
             if role == "picture" and 0 < w*h < 980000]
    if not areas:
        return None
    largest = max(areas)
    return sum(area * 8 >= largest for area in areas)


def reference_candidates(catalog: list[dict], job: str, items: int, images: int | None, *,
                         reserve: tuple[float, float, float, float] | None = None,
                         technique: str | None = None) -> list[dict]:
    """Prefer a known relationship and item count. Zero available photos does not veto sourcing."""
    if reserve is not None:
        x, y, w, h = reserve
        if not (0 <= x < x+w <= 1 and 0 <= y < y+h <= 1):
            raise ValueError("Use fractional X Y W H entirely inside the working area for --reserve")

    def rank(row):
        n = row["items"]
        # One view per item is a useful hint for peer/sequence studies. Grouped
        # evidence, charts and processes can have many views per semantic unit.
        windows = _picture_windows(row)
        fit = 0
        if n is None and job in {"sequence", "collection", "team", "proof", "partners"}:
            fit = abs(windows - items) if windows else math.inf
        return (0 if n == items else 1 if n is None else 2, _clearance(row, reserve),
                abs((n or items) - items), fit, abs(row["images"] - images) if images else 0, row["page"])

    matches = sorted((row for row in catalog if row["job"] == job and
                      (not technique or technique in row.get("design", {}).get("treatments", {}))), key=rank)
    return [dict(catalog=row.get("catalog"), page=row["page"], items=row["items"],
                 images=row["images"], picture_windows=_picture_windows(row), charts=row["charts"],
                 treatments=list(row.get("design", {}).get("treatments", {})),
                 effects=[name for name in ("scene3d", "reflection", "softEdge", "prstTxWarp", "custGeom")
                          if name in row["objects"] and (name != "prstTxWarp" or "design" not in row or
                                                        "warped-type" in row["design"].get("treatments", {}))])
            for row in matches[:3]]


def read_catalog(path: Path) -> list[dict]:
    """Keep numeric study data separate from the private bank and all slide content."""
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("Use the list produced by layout_bank.py catalog")
    for row in rows:
        if (not isinstance(row, dict) or row.get("job") not in RECIPES or not isinstance(row.get("objects"), dict)
                or any(type(row.get(k)) is not int or row[k] < 0 for k in ("page", "images", "charts"))
                or row["page"] < 1 or (row.get("items") is not None and
                                      (type(row["items"]) is not int or row["items"] < 1))):
            raise ValueError(f"Invalid composition study in {path.name}")
        design = row.get("design", {})
        if not isinstance(design, dict) or not isinstance(design.get("treatments", {}), dict):
            raise ValueError(f"Invalid treatment study in {path.name}")
        row.setdefault("items", None)
        row["catalog"] = path.name
    return rows


def _study(catalog, page):
    rows = [entry for entry in catalog if entry["page"] == page]
    if len(rows) != 1 or not rows[0].get("regions"):
        raise ValueError("Choose a page with regions in a single layout catalog")
    return rows[0]


def catalog_regions(catalog: list[dict], page: int, frame: tuple[float, float, float, float]) -> dict:
    """Fit a chosen page's approximate content rectangles to a new working area."""
    row = _study(catalog, page)
    x, y, w, h = frame
    if not all(math.isfinite(v) for v in frame) or min(w, h) <= 0:
        raise ValueError("Use a finite frame with positive dimensions")
    boxes = {}
    counts = {}
    for role, u, v, a, b in row["regions"]:
        if (role not in ("text", "picture", "chart", "table", "graphic")
                or any(type(k) is not int for k in (u, v, a, b))
                or min(u, v) < 0 or min(a, b) <= 0 or max(u + a, v + b) > 1000):
            raise ValueError("Invalid normalized region")
        counts[role] = counts.get(role, 0) + 1
        rect = (x + w*u/1000, y + h*v/1000, w*a/1000, h*b/1000)
        boxes[f"{role}-{counts[role]}"] = tuple(round(k, 4) for k in rect)
    return boxes


def catalog_clips(catalog: list[dict], page: int, boxes: dict) -> dict:
    """Place simple learned picture contours in the caller's current slide-space rectangles."""
    clips = {}
    for key, path in _study(catalog, page).get("clips", {}).items():
        if key not in boxes or not key.startswith("picture-"):
            continue
        if path in ("roundRect", "ellipse", "parallelogram", "round2SameRect"):
            clips[key] = path
            continue
        x, y, w, h = boxes[key]
        parts = []
        for op, *points in path:
            if len(points) != {"M": 1, "L": 1, "C": 3, "Z": 0}.get(op):
                raise ValueError("Invalid picture contour")
            parts.append(op)
            for u, v in points:
                if not (math.isfinite(u) and math.isfinite(v)):
                    raise ValueError("Invalid contour coordinates")
                parts.append(f"{x+w*u:.5f} {y+h*v:.5f}")
        clips[key] = " ".join(parts)
    return clips


def main(argv: list[str] | None = None) -> int:
    from pptx_ooxml.layout_techniques import TREATMENTS

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    parser.add_argument("--project", type=Path, help="Associate the query with an existing project workflow log")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--job", choices=tuple(RECIPES), action="append")
    mode.add_argument("--page", type=int, help="Scale one catalog study to --frame")
    parser.add_argument("--items", type=int, help="Semantic units, independent of image count")
    parser.add_argument("--images", type=int, help="Available photos, including zero")
    parser.add_argument("--technique", choices=sorted({*TREATMENTS.values(), "alpha-gradient"}),
                        help="Restrict reference matches to one observed treatment")
    parser.add_argument("--reserve", type=float, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="Prefer studies with this area clear of pictures and charts, in fractions of the frame")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--catalog", type=Path, help="Use only the supplied content-free catalog")
    sources.add_argument("--no-local", action="store_true", help="Propose new regions without local studies")
    parser.add_argument("--frame", type=float, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="Output coordinates, e.g. 64 80 1152 520 in slide units or 0 0 1 1 for fractions")
    parser.add_argument("--gap", type=float,
                        help="Job layout gutter in frame units (default 16, or 0 inside the unit square)")
    args = parser.parse_args(argv)
    try:
        if args.page is not None:
            if not args.catalog or not args.frame:
                raise ValueError("Provide --catalog and --frame with --page")
            catalog = read_catalog(args.catalog)
            boxes = catalog_regions(catalog, args.page, args.frame)
            print(json.dumps({"page": args.page, "boxes": boxes, "clips": catalog_clips(catalog, args.page, boxes),
                              "design": _study(catalog, args.page).get("design", {})}))
            return 0
        if args.items is None:
            raise ValueError("Provide --items with --job")
        options = [recommend(job, args.items, args.images) for job in args.job]
        catalog = []
        if args.catalog:
            catalog = read_catalog(args.catalog)
        elif not args.no_local:
            for path in sorted(_STUDIES.glob("*.regions.json")):
                try:
                    catalog.extend(read_catalog(path))
                except (OSError, ValueError, TypeError) as exc:
                    print(f"Skipping {path.name}: {exc}", file=sys.stderr)
        if catalog or args.catalog:
            for option in options:
                option["references"] = reference_candidates(catalog, option["job"], args.items, args.images,
                                                            reserve=args.reserve, technique=args.technique)
        if args.frame:
            for option in options:
                option["boxes"] = composition_regions(option["job"], args.items, args.frame, gap=args.gap)
        print(json.dumps(options, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Composition recall failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
