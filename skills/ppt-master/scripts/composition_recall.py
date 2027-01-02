#!/usr/bin/env python3
"""PPT Master - Composition Recall

Turn a communication job and its semantic units into editable regions and
material suggestions. No deck, image provider or reference file is required.

Usage:
    python3 scripts/composition_recall.py --job team --items 6

Examples:
    python3 scripts/composition_recall.py --methods
    python3 scripts/composition_recall.py --list --method grouped-evidence
    python3 scripts/composition_recall.py --list --group C034
    python3 scripts/composition_recall.py --motion carousel
    python3 scripts/composition_recall.py --job channels --items 2 --images 6
    python3 scripts/composition_recall.py --job timeline --items 5 --images 0
    python3 scripts/composition_recall.py --job overview --items 1 --aspects 16:9 --preview options.png
    python3 scripts/composition_recall.py --catalog studio.regions.json --page 380 --frame 0 0 1280 720

Dependencies:
    Local PPT Master authoring helpers for region geometry. PNG previews use
    rsvg-convert, CairoSVG or Pillow. See scripts/docs/svg-pipeline.md.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations, groupby
from pathlib import Path
from typing import TYPE_CHECKING, Collection, Sequence

if TYPE_CHECKING:
    from svg_slide import (
        Frame,
        Group,
        Rect,
        Slide,
    )

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from cli_args import expand_rect_args  # noqa: E402
from composition_methods import attach_methods, browse_methods  # noqa: E402
from console_encoding import configure_utf8_stdio  # noqa: E402
from pptx_effects import picture_effect_attributes  # noqa: E402

_BUILTIN_STUDIES = _SCRIPTS.parent / "templates/compositions"
_STUDIES = _SCRIPTS.parent / "templates/local/compositions"
_CATALOG_ERRORS = (OSError, ValueError, TypeError, KeyError, RuntimeError, ArithmeticError, SyntaxError)
_FAMILIES = ("panorama", "collage", "contour", "lettering", "object", "grouping", "breakout", "focus", "reveal")
_PAGE_ROLES = ("cover", "toc", "section", "content", "ending")
_SILHOUETTE_TONES = ("restrained", "expressive")
_MOTION_KINDS = ("carousel", "focus-swap", "orbit")


def _library_catalog(name: str) -> list[dict]:
    """Resolve a library name once for discovery, CLI queries and Slide.study()."""
    local, builtin = _STUDIES / name, _BUILTIN_STUDIES / name
    path = local if local.is_file() else builtin
    try:
        # Only return a bare name if the CLI cannot mistake it for a working-directory file.
        return read_catalog(path, absolute=Path(name).is_file())
    except _CATALOG_ERRORS as exc:
        if path != local or not builtin.is_file():
            raise
        print(f"Skipping {name}: {exc}", file=sys.stderr)
        return read_catalog(builtin, absolute=True)


def load_study(catalog: str | Path, *, cli: bool = False) -> list[dict]:
    """Honor explicit paths and preserve CLI lookup of existing working-directory files."""
    path = Path(catalog)
    if path.name == str(catalog) and not (cli and path.is_file()):
        if (_STUDIES / path).is_file() or (_BUILTIN_STUDIES / path).is_file():
            return _library_catalog(path.name)
    return read_catalog(path, absolute=True)


def _load_discovered_catalogs() -> list[dict]:
    names = {path.name for root in (_STUDIES, _BUILTIN_STUDIES) for path in root.glob("*.regions.json")}
    rows = []
    for name in sorted(names):
        try:
            rows.extend(_library_catalog(name))
        except _CATALOG_ERRORS as exc:
            print(f"Skipping {name}: {exc}", file=sys.stderr)
    return rows


# Test a perceptual relationship before selecting a treatment. These prompts
# also work without a study library and when an entirely flat design fits.
_DESIGN_TESTS = {
    "overview": ("At thumbnail size, do the headline and subject share a focal point? Protect a "
                 "subject with keep=(u,v,w,h) in source fractions and avoid=title_box in slide "
                 "units. For text on a shaped photo try overlay=s.scrim_fill(side='bottom', "
                 "extent=.5)."),
    "inspect": ("Use one landmark to match the overview and zoom. Verify the count, position "
                "and target of each explanatory mark."),
    "collection": ("At thumbnail size, does the outer contour unite the set and leave room for its claim? "
                   "At full size, can the viewer still identify the subject in the narrowest window?"),
    "compare": ("Hold the basis fixed, including specified denominators. Does the visible "
                "difference support the claim at thumbnail size?"),
    "channels": ("Make each caption and its pictures read as one group by proximity or a shared "
                 "ground. Leave more space between groups."),
    "features": ("Keep callouts visually attached to their subject. Reduce the contrast of "
                 "links before reducing label size."),
    "product": ("Keep a consistent scale, light direction and contact plane across views. Make "
                "the defining detail easy to inspect."),
    "sequence": ("Use a recurring visual cue to carry the eye between changes. Check that the "
                 "order survives removal of numbering."),
    "device": ("Separate the housing from the screen. Keep content crisp and put depth on the "
               "housing if it helps."),
    "proof": ("Use overlap or perspective only for an overview. Show the proof itself front-on "
              "when it must be read."),
    "partners": ("Balance optical weight across marks of different proportions. Preserve logo "
                 "colors and clear space."),
    "team": "Equalize eye lines, head sizes and lighting. Check that framing does not invent rank.",
    "lead": ("Can the viewer pick out the lead with all captions hidden? Keep its decisive gesture intact "
             "and give the supporting views a common rhythm and consistent caption placement."),
    "timeline": ("Trace the dates without the picture. Every label should belong to exactly one stop. "
                 "If the question is how long, compare durations on a shared time scale."),
    "process": ("Carry a stage's visual identity from the step to its explanation. Check "
                "direction at every turn without relying on color."),
    "schedule": ("Let alignment carry time and contrast carry exceptions. Keep decoration clear "
                 "of the date scale."),
    "metrics": ("Recompute rates from source counts using the specified denominator. Match "
                "series marks, values and units at projection size."),
    "geography": ("Use the place outline for identity or a verified map for location. Keep the "
                  "base quieter than the observation."),
    "review": ("Give outcomes more weight than supporting detail. Repeat a clear visual link "
               "between a claim and its evidence."),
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
                       "Follow a real edge or sight line to the thesis. If windows frame a scene, find the "
                       "landmark first. Move the seams around it and let the view continue through the gaps.",
                       "Use a single visual analogy or bespoke diagram if a literal scene is weak."),
    "inspect": Recipe("field", "One clear overview with enough resolution for the details",
                      "Keep the original visible. Use view = g.photo_view(box, file, marks=...) and "
                      "view.detail(other_group, inset, region) for each crop. Define optional marks once. "
                      "See svg_slide.py describe photo for source coordinates and editable overlays.",
                      "Keep the complete original and transcribe critical text when detail is too small."),
    "collection": Recipe("band", "Peer views with compatible scale and focal points clear of cut edges",
                         "For a retrospective, draw one outline around the set, reserve a recess for the title, "
                         "then divide it around the subjects. For a chooser, keep the index fixed and repeat "
                         "the selected source at a larger scale with an independent crop. "
                         "Preserve complete edges with g.photos(*box, files, layout='album') or use 'gallery' "
                         "for equal area. Use 'fan' for a shared arc, 'wall' for curved rows that adapt to the "
                         "count, or 'poster' for a filled field. Reserve reorder=True for unordered peers. "
                         "Use labels= for captions, border_width with border= for framing, or s.photo_groups "
                         "with ids= and hrefs= for separate entrances and jumps. See svg_slide.py describe photo.",
                         "Use a single panorama across wave windows only if the source is one scene."),
    "compare": Recipe("columns", "Comparable angles and dimensions",
                      "Use a common baseline. For alternate proposals in one scene, use "
                      "v = g.photo_view(box, file) then v.variant(other_group, box2, marks=[(region, painter)]). "
                      "Keep the viewpoint fixed. See svg_slide.py describe photo. For distinct photos, "
                      "align native metrics under the matching pictures.",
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
                    "Keep full page edges visible with g.photos(*box, files, layout='album') for inspection."),
    "partners": Recipe("matrix", "Exact marks grouped by the supplied relationship",
                       "Use fit='contain' with equal optical weight. Separate categories before balancing rows.",
                       "Give each line of business its own field with a real product as anchor."),
    "team": Recipe("matrix", "Comparable portraits or identity cues",
                   "Pair each identity with its role. Equal visual weight protects peer relationships.",
                   "Use lead only for a source-confirmed difference in roles."),
    "lead": Recipe("leader", "A confirmed lead with supporting members or examples",
                   "Size the main opening around the defining action. Fit supporting views into the remaining "
                   "space along a shared edge. Keep each supporting name beside its evidence.",
                   "Use peers when hierarchy is uncertain."),
    "timeline": Recipe("track", "A clear path, landscape contour or recurring stage marker",
                       "Place the longest milestone first, then lay out all dates and evidence in reading order. "
                       "For alternating labels, shape each edge of the picture band around the copy on that side.",
                       "Use an independent line if the supplied scene doubles back. Distance need not imply duration."),
    "process": Recipe("columns", "A change of state or handoff visible at each step",
                      "Use s.diagram or a native sequence of labeled views. "
                      "Bind connectors to the actual dependencies.",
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
        if job == "inspect" and items > 1:
            # Preserve the two original regions. Offer individual insets inside the side region.
            for i, slot in enumerate(side.split_v(items, gap=gap), 1):
                image, text = (slot.split_h([1, 1], gap=gap) if slot.w >= 1.8 * slot.h
                               else slot.split_v([3, 1], gap=gap))
                place(f"detail-{i}", image)
                place(f"caption-{i}", text)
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
    if job == "inspect" and items > 1:
        action += f" For {items} details, use detail-N and caption-N inside comment, or spread across slides."
    if job == "collection" and items == 1 and images in (None, 0, 1):
        action = "Use g.photo(*box, source) for one view. Keep the subject and headline together."
    elif job == "collection" and images == 1:
        action = (f"For one continuous scene try g.photos(*box, source, layout='wave', count={items}). "
                  "Fit the whole scene once, including the gutters. Move a seam if it splits the focal subject. "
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


def _clearance(row, reserve, frame=None):
    """Penalize media/data occupying copy space (2), or dense pure-text grids overlapping it (1)."""
    if reserve is None:
        return 0
    if not row.get("regions"):
        return 1
    x, y, w, h = (1000*n for n in reserve)
    clips_map = row.get("clips") or {}
    canvas = None
    picture = 0
    has_non_text = False
    text_overlap = False
    for role, u, v, a, b in row["regions"]:
        if role == "picture":
            picture += 1
            if a*b >= 980000 or ("picture_slots" in row and picture not in row["picture_slots"]):
                continue
        if role == "text":
            if x < u+a and u < x+w and y < v+b and v < y+h:
                text_overlap = True
            continue
        has_non_text = True
        if x < u+a and u < x+w and y < v+b and v < y+h:
            key = f"picture-{picture}"
            if role == "picture" and key in clips_map:
                if canvas is None:
                    canvas = _picture_frame(row, frame)
                cw, ch = canvas
                box = (cw * u / 1000, ch * v / 1000, cw * a / 1000, ch * b / 1000)
                target = (reserve[0] * cw, reserve[1] * ch, reserve[2] * cw, reserve[3] * ch)
                projected = catalog_clips([row], row["page"], {key: box}).get(key)
                from photo_layout import contour_intersects_rect

                if not contour_intersects_rect(box, projected, target):
                    continue
            return 2
    if not has_non_text and text_overlap:
        return 1
    return 0


def _checked_regions(row):
    for role, u, v, a, b in row.get("regions", ()):
        if (role not in ("text", "picture", "chart", "table", "graphic")
                or any(type(k) is not int for k in (u, v, a, b))
                or min(u, v) < 0 or min(a, b) <= 0 or max(u + a, v + b) > 1000):
            raise ValueError("Invalid normalized region")
        yield role, u, v, a, b


def _windows(row, role):
    boxes = (box for kind, *box in _checked_regions(row) if kind == role)
    return [(i, *box) for i, box in enumerate(boxes, 1)]


def _principal_pictures(row):
    """Use curated windows when present, otherwise exclude wallpaper and small ornaments."""
    windows = _windows(row, "picture")
    if "picture_slots" in row:
        slots = row["picture_slots"]
        if (not isinstance(slots, list) or not slots
                or any(type(n) is not int or not 1 <= n <= len(windows) for n in slots)
                or len(slots) != len(set(slots))):
            raise ValueError("Choose distinct existing picture numbers for picture_slots")
        return [windows[n - 1] for n in slots]
    windows = [slot for slot in windows if slot[3]*slot[4] < 980000]
    largest = max((w*h for _, _, _, w, h in windows), default=0)
    return [slot for slot in windows if slot[3]*slot[4]*8 >= largest]


def _picture_windows(row):
    return len(_principal_pictures(row)) or None


def _for_inputs(row, count):
    """Select the reviewed foreground when its count matches, or retain the original windows."""
    slots = row.get("foreground_slots")
    if not slots or "picture_slots" in row:
        return row
    if len(slots) != count:
        slots = [slot[0] for slot in _picture_order(row)]
    return dict(row, picture_slots=slots)


def _same_band(start, size, other, extent):
    overlap = min(start + size, other + extent) - max(start, other)
    return overlap >= min(size, extent) / 2


def _reading_rows(windows):
    """Read across a staggered row before descending to the next row."""
    pending = sorted(windows, key=lambda s: s[2] + s[4] / 2)
    while pending:
        _, _, top, _, height = pending[0]
        row, later = [], []
        for slot in pending:
            _, _, y, _, h = slot
            (row if _same_band(y, h, top, height) else later).append(slot)
        yield sorted(row, key=lambda s: s[1] + s[3] / 2)
        pending = later


def _reading_order(windows):
    return [slot for band in _reading_rows(windows) for slot in band]


def _picture_order(row):
    windows = _principal_pictures(row)
    return windows if "picture_slots" in row else _reading_order(windows)


def _motion_slots(row):
    """Keep original picture numbers, in reading order, including any curated focus."""
    motion = row.get("motion", {})
    numbers = [n for n, *_ in _picture_order(row)]
    slots = motion.get("main_slots", numbers)
    if (not isinstance(slots, list) or len(slots) < 2 or any(type(n) is not int for n in slots)
            or slots != [n for n in numbers if n in slots]):
        raise ValueError("Choose at least two distinct main picture slots in reading order")
    active = motion.get("active_slot", slots[0])
    if type(active) is not int or active not in slots:
        raise ValueError("Choose an active_slot among the main picture slots")
    return slots, active


def _photo_inputs(row, windows):
    if row.get("panorama"):
        return 1
    if "picture_sources" in row:
        return max(row["picture_sources"])
    return windows


def _extent(boxes):
    """Enclose the current windows, including the space hidden by gutters."""
    x = min(box[0] for box in boxes)
    y = min(box[1] for box in boxes)
    return x, y, max(b[0] + b[2] for b in boxes) - x, max(b[1] + b[3] for b in boxes) - y


def panorama_crops(boxes: dict, size: tuple[float, float], focal: tuple[float, float] | None = None) -> dict:
    """Map one source across selected, possibly edited windows using the photo array geometry."""
    from photo_layout import PhotoWindow
    from svg_slide import Rect, _source_window

    if not boxes or len(size) != 2 or any(not math.isfinite(v) or v <= 0 for v in size):
        raise ValueError("Supply picture windows and positive source dimensions")
    if focal is None:
        focal = (.5, .5)
    if len(focal) != 2 or any(type(v) not in (float, int) or not 0 <= v <= 1 for v in focal):
        raise ValueError("Supply one panorama focal point in the unit square")
    frames = {k: tuple(Rect(*box)) for k, box in boxes.items()}
    parent = _extent(frames.values())
    scale = max(parent[2] / size[0], parent[3] / size[1])
    if not all(math.isfinite(v * scale) for v in size):
        raise ValueError("Choose a finite panorama scale")
    crops = {key: PhotoWindow(box).source_crop(parent, size, focal) for key, box in frames.items()}
    for crop in crops.values():
        _source_window(*crop)
    return crops


def _picture_frame(row, frame):
    w, h = row.get("canvas_px", (1280, 720))
    if frame is not None:
        _, _, fw, fh = frame
        w, h = (w * fw, h * fh) if max(fw, fh) <= 1 else (fw, fh)
    if not all(math.isfinite(v) and v > 0 for v in (w, h)):
        raise ValueError("Use a positive finite frame for picture matching")
    return w, h


def _zone(slot):
    """Name the nearest edge to a normalized slot center, or the middle third."""
    _, x, y, w, h = slot
    dx, dy = x + w/2 - 500, y + h/2 - 500
    if max(abs(dx), abs(dy)) < 1000/6:
        return "center"
    if abs(dx) > abs(dy):
        return "left" if dx < 0 else "right"
    return "top" if dy < 0 else "bottom"


def _layout_summary(row, frame):
    """Describe the main windows and the two busiest copy zones without dumping coordinates."""
    parts = []
    pictures = _principal_pictures(row)
    if pictures:
        w, h = _picture_frame(row, frame)
        ratios = [w*a / (h*b) for _, _, _, a, b in pictures]
        shapes = Counter("wide" if r > 1.2 else "tall" if r < 1/1.2 else "square" for r in ratios)
        shape, count = shapes.most_common(1)[0]
        if count * 2 <= len(pictures):
            shape = "mixed"
        rows = list(_reading_rows(pictures))
        if len(pictures) == 1:
            pattern = _zone(pictures[0])
        elif any(_same_band(a[1], a[3], b[1], b[3]) for band in rows for a, b in zip(band, band[1:])):
            pattern = "layered"
        elif len(rows) == 1:
            pattern = "row"
        elif len(rows) == len(pictures):
            first, last = rows[0][0], rows[-1][0]
            shift = (last[1] + last[3]/2) - (first[1] + first[3]/2)
            pattern = "stack" + (" down-left" if shift < -100 else " down-right" if shift > 100 else "")
        else:
            pattern = f"{len(rows)} rows"
        parts.append(f"{len(pictures)} {shape} {pattern}")
    else:
        parts.extend(dict.fromkeys(role for role, *_ in row.get("regions", ()) if role != "text"))
    text_rows = list(_reading_rows(_windows(row, "text")))
    if text_rows:
        zones = Counter(_zone(slot) for band in text_rows for slot in band)
        label = "text" if pictures or len(text_rows) == 1 else f"text ({len(text_rows)} rows)"
        parts.append(label + " " + "/".join(zone for zone, _ in zones.most_common(2)))
    return ", ".join(parts) or "no regions"


def catalog_picture_fit(row: dict, aspects, *, frame=None, reorder: bool = False) -> dict | None:
    """Bind sources to principal picture slots. Retention is measured before silhouette clipping."""
    if not aspects or any(type(a) not in (int, float) or not math.isfinite(a) or a <= 0 for a in aspects):
        raise ValueError("Provide one finite positive source aspect ratio per picture")
    row = _for_inputs(row, len(aspects))
    windows = _picture_order(row)
    w, h = _picture_frame(row, frame)
    if row.get("panorama"):
        if len(aspects) != 1:
            return None
        _, _, a, b = _extent([slot[1:] for slot in windows])
        ratio = w * a / (h * b)
        retained = min(aspects[0], ratio) / max(aspects[0], ratio)
        return {"slots": [slot[0] for slot in windows], "box_retained": [round(retained, 4)], "panorama": True}
    if _photo_inputs(row, len(windows)) != len(aspects):
        return None
    targets = [(i, w * a / (h * b)) for i, _, _, a, b in windows]
    if "picture_sources" in row:
        # An enlarged view and its thumbnail retain identity, but each crops independently.
        kept = [1.0] * len(aspects)
        for source, (_, ratio) in zip(row["picture_sources"], targets, strict=True):
            aspect = aspects[source - 1]
            kept[source - 1] = min(kept[source - 1], min(aspect, ratio) / max(aspect, ratio))
        return {"slots": [i for i, _ in targets], "picture_sources": row["picture_sources"],
                "box_retained": [round(k, 4) for k in kept]}

    def fit(positions):
        kept = [round(min(a, r) / max(a, r), 4) for a, (_, r) in zip(aspects, positions)]
        return (min(kept), sum(kept)), {"slots": [i for i, _ in positions], "box_retained": kept}

    score, plan = fit(targets)
    if reorder:
        # Matching sorted aspect ratios minimizes the worst absolute log-ratio
        # error. Keep reading order on ties, including equal-size windows.
        indices = sorted(range(len(aspects)), key=aspects.__getitem__)
        sorted_targets = sorted(targets, key=lambda target: target[1])
        matched = [target for _, target in sorted(zip(indices, sorted_targets))]
        alternative, proposed = fit(matched)
        if alternative > score:
            return proposed
    return plan


_PICTURE_STYLES = frozenset({"shadow", "reflection", "bevel", "camera", "inner-shadow",
                             "soft-edge", "picture-opacity"})


def _picture_layers(row, selected, scale=1):
    """Keep unsupported study data available for inspection, outside authoring options."""
    for name, targets in row.get("design", {}).get("treatments", {}).items():
        if name not in selected:
            continue
        for role in ("picture", "picture-fill"):
            for layer in targets.get(role, []):
                settings = layer["settings"]
                objects = layer["objects"]
                if (not isinstance(settings, dict) or not isinstance(objects, list)
                        or any(n is not None and type(n) is not int for n in objects)):
                    raise ValueError("Invalid picture treatment layer")
                if name == "picture-opacity":
                    opacity = settings.get("opacity")
                    if type(opacity) in (int, float) and 0 <= opacity <= 1:
                        yield name, objects, "opacity", opacity
                    continue
                key = name.replace("-", "_")
                try:
                    value = {k: v * scale if k.endswith("_pt") else v for k, v in settings.items()}
                    if name == "soft-edge":
                        value = value["radius_pt"] / .75
                    picture_effect_attributes({key: value})
                except (KeyError, TypeError, ValueError, OverflowError):
                    # Older studies may contain unresolved theme placeholders or unsupported fields.
                    continue
                yield name, objects, key, value


def _linked_treatments(row):
    links = row.get("picture_ids", {})
    if "picture_slots" in row:
        ids = {links[f"picture-{i}"] for i in row["picture_slots"] if f"picture-{i}" in links}
    else:
        ids = set(links.values())
    if not ids:
        return []
    return list(dict.fromkeys(name for name, objects, _, _ in _picture_layers(row, _PICTURE_STYLES)
                              if ids.intersection(objects)))


def _overlapping_pairs(windows):
    """Count nearly coincident frames without assuming they share a source."""
    count = 0
    for (_, x, y, w, h), (_, u, v, a, b) in combinations(windows, 2):
        dx = max(0, min(x + w, u + a) - max(x, u))
        dy = max(0, min(y + h, v + b) - max(y, v))
        intersection = dx * dy
        if 10 * intersection >= 9 * (w * h + a * b - intersection):
            count += 1
    return count


# Contour tag and silhouette bucket for shipped studio studies.
# Buckets diversify --sample picks across distinct visual genres rather than repeating one look.
_STUDIO_CONTOURS: dict[int, tuple[str, str]] = {
    # lattice: diamond, honeycomb, hexagon and mosaic apertures
    67: ("diamond-aperture-lattice", "lattice"),
    215: ("rounded-mosaic-grid", "lattice"),
    227: ("interlocking-diamonds", "lattice"),
    287: ("diagonal-diamond-grid", "lattice"),
    311: ("sloping-diamond-grid", "lattice"),
    312: ("honeycomb-aperture", "lattice"),
    320: ("hexagon-ring", "lattice"),
    # organic-aperture: teardrops, petals, brushstrokes, lobed and pointed openings
    85: ("brushstroke-sweep", "organic-aperture"),
    195: ("four-lobe-triptych", "organic-aperture"),
    206: ("pointed-aperture", "organic-aperture"),
    285: ("four-petal-aperture", "organic-aperture"),
    398: ("teardrop-cross-aperture", "organic-aperture"),
    # arch-capsule: arches, rounded capsules, circular orbs
    126: ("rising-arch-capsules", "arch-capsule"),
    196: ("hanging-capsules", "arch-capsule"),
    258: ("opposing-diagonal-capsules", "arch-capsule"),
    350: ("diagonal-capsule-bars", "arch-capsule"),
    412: ("three-capsule-breakout", "arch-capsule"),
    453: ("dual-circle-reveal", "arch-capsule"),
    454: ("portrait-orbit-focus", "arch-capsule"),
    456: ("central-arch", "arch-capsule"),
    # sweeping-curve: arcs, radial sectors, fans, organic contours
    54: ("curved-photo-sweep", "sweeping-curve"),
    96: ("curved-edge-icons", "sweeping-curve"),
    101: ("rising-peak-silhouette", "sweeping-curve"),
    115: ("parallel-s-curve", "sweeping-curve"),
    123: ("curved-hero-inset", "sweeping-curve"),
    271: ("radial-hub-triptych", "sweeping-curve"),
    342: ("inward-arc-wall", "sweeping-curve"),
    383: ("dual-curve-bridge", "sweeping-curve"),
    390: ("curved-ring-page", "sweeping-curve"),
    391: ("radial-sector-wheel", "sweeping-curve"),
    411: ("sloping-contour-edge", "sweeping-curve"),
    413: ("large-arc-gallery", "sweeping-curve"),
    414: ("upright-fan-arc", "sweeping-curve"),
    416: ("winding-timeline-band", "sweeping-curve"),
    # geometric-slanted: stepped openings, slanted panels, filmstrips, converging wings
    145: ("aligned-slanted-panels", "geometric-slanted"),
    183: ("angled-seam-sequence", "geometric-slanted"),
    205: ("tilted-filmstrips", "geometric-slanted"),
    213: ("alternating-slanted-frames", "geometric-slanted"),
    236: ("slanted-portrait-bands", "geometric-slanted"),
    265: ("tapering-paired-wings", "geometric-slanted"),
    359: ("converging-lens-panels", "geometric-slanted"),
    380: ("stepped-openings", "geometric-slanted"),
    # folded-ribbon: folded louvers, accordion folds, and warped/concave ribbons
    159: ("undulating-quad-ribbon", "folded-ribbon"),
    165: ("folded-triptych", "folded-ribbon"),
    307: ("folded-louver-panels", "folded-ribbon"),
    331: ("concave-triptych-arc", "folded-ribbon"),
    337: ("curved-five-panel-ribbon", "folded-ribbon"),
    397: ("accordion-fold-ribbon", "folded-ribbon"),
    # focus/breakout/lettering/diagram hubs (tagged for clarity, held out of general silhouette --sample)
    3: ("circular-hub-icons", "diagram-hub"),
    79: ("cutout-rising-band", "breakout-layer"),
    99: ("spaced-digit-backdrop", "lettering-overlay"),
    113: ("receding-focus-five", "focus-overlap"),
    375: ("foreshortened-breakout", "breakout-layer"),
    452: ("angled-device-breakout", "breakout-layer"),
}

# Curated high-craft sculpted silhouette gems from shipped creative.regions.json & business.regions.json
# (referenced read-only by --sample/--role without merging or renumbering catalogs).
_CREATIVE_CONTOURS: dict[int, tuple[str, str]] = {
    3: ("quarter-circle-corner", "sweeping-curve"),
    7: ("rising-semicircle-hub", "arch-capsule"),
    14: ("curved-top-banner", "sweeping-curve"),
    16: ("central-circle-orbit", "arch-capsule"),
    22: ("staggered-slanted-pair", "geometric-slanted"),
    30: ("opposing-arch-wings", "arch-capsule"),
    44: ("semicircular-dome-quad", "sweeping-curve"),
    53: ("staggered-semicircle-grid", "arch-capsule"),
    63: ("triple-slanted-panels", "geometric-slanted"),
    99: ("triple-peak-silhouettes", "geometric-slanted"),
}
_BUSINESS_CONTOURS: dict[int, tuple[str, str]] = {
    201: ("bottom-wave-horizon", "sweeping-curve"),
    450: ("gentle-s-curve-panel", "sweeping-curve"),
    485: ("curved-photo-wall", "sweeping-curve"),
    506: ("horizontal-d-arch", "arch-capsule"),
    527: ("circular-medallion-split", "arch-capsule"),
}

# Natural page-role affinities aligned with flat data-pptx-page-role (cover, toc, section, content, ending).
# Breathing/quote pause slides draw from section/ending roles.
_STUDIO_ROLES: dict[int, tuple[str, ...]] = {
    # High-impact single-photo covers, dividers, breathing pauses & endings
    67: ("cover", "section"),
    85: ("cover", "section", "ending"),
    115: ("cover", "section", "content", "ending"),
    126: ("cover", "section", "ending"),
    196: ("cover", "section", "ending"),
    206: ("section", "content"),
    215: ("cover", "section"),
    258: ("cover", "section", "content", "ending"),
    307: ("cover", "section", "content"),
    312: ("cover", "section"),
    350: ("cover", "section", "ending"),
    380: ("cover", "section", "content", "ending"),
    383: ("cover", "section", "content", "ending"),
    398: ("cover", "section", "ending"),
    456: ("content",),
    # Natural TOC / agenda / hub & timeline contours
    3: ("toc", "content"),
    96: ("toc", "content"),
    99: ("section", "content"),
    101: ("content",),
    390: ("content",),
    411: ("toc", "content"),
    416: ("content",),
    # Multi-photo covers, finales, TOCs & content showcases
    2: ("content",),
    54: ("cover", "ending"),
    79: ("content",),
    113: ("content",),
    123: ("content",),
    145: ("section", "content"),
    159: ("content",),
    165: ("section", "content"),
    183: ("toc", "content"),
    195: ("toc", "content"),
    205: ("cover", "ending", "content"),
    213: ("content",),
    227: ("toc", "content"),
    236: ("content",),
    242: ("content",),
    265: ("ending", "section", "content"),
    271: ("toc", "section", "content"),
    285: ("cover", "section", "content", "ending"),
    287: ("cover", "ending"),
    297: ("content",),
    311: ("cover", "ending"),
    320: ("section", "content"),
    331: ("section", "content"),
    337: ("content",),
    342: ("cover", "ending"),
    359: ("ending", "content"),
    375: ("content",),
    388: ("content",),
    391: ("content",),
    397: ("content",),
    412: ("section", "content"),
    413: ("content", "ending"),
    414: ("cover", "section", "content", "ending"),
    452: ("content",),
    453: ("section", "content"),
    454: ("content",),
}
_CREATIVE_ROLES: dict[int, tuple[str, ...]] = {
    3: ("cover", "toc", "section", "content", "ending"),
    7: ("toc", "content"),
    14: ("cover", "section", "ending"),
    16: ("toc", "content"),
    22: ("cover", "section", "content", "ending"),
    30: ("cover", "section", "content", "ending"),
    44: ("ending", "section", "cover"),
    53: ("toc", "content"),
    63: ("cover", "section", "content", "ending"),
    99: ("cover", "section", "content", "ending"),
}
_BUSINESS_ROLES: dict[int, tuple[str, ...]] = {
    201: ("cover", "section", "ending"),
    450: ("cover", "section", "content", "ending"),
    485: ("cover", "ending"),
    506: ("cover", "section", "toc", "content", "ending"),
    527: ("cover", "section", "toc", "content", "ending"),
}

# Restrained architectural/geometric contours suited to formal or executive topics;
# all other tagged silhouettes carry an expressive/artistic tone.
_RESTRAINED_STUDIO_PAGES = frozenset({
    3, 54, 96, 145, 183, 205, 265, 271, 287, 311, 342, 359, 380, 390, 391, 411, 413, 414, 416, 452, 456,
})
_RESTRAINED_CREATIVE_PAGES = frozenset({3, 7, 14, 16, 22, 30, 44, 63})
_RESTRAINED_BUSINESS_PAGES = frozenset({450, 485, 506, 527})

_FLEXIBLE_STUDIO_PAGES = frozenset({145, 258, 398, 196, 126, 380, 307, 165, 159, 331, 227, 285, 414})
_FLEXIBLE_CREATIVE_PAGES = frozenset({22, 30, 44, 63, 99})
_FOLDED_CAUTION_PAGES = frozenset({159, 165, 307, 331, 337, 397})
_SPECIALIZED_SAMPLE_SKIP = frozenset({3, 96, 101, 113, 390, 416})
_FOLDED_CAUTION = (
    "Folded/curved seams can kink focal landmarks or portraits; align horizons continuously across seams "
    "and avoid forcing unrelated photos into folded ribbons."
)


def _is_builtin_studio(row: dict) -> bool:
    return bool(row.get("_builtin_studio")) and type(row.get("page")) is int


def _is_builtin_creative(row: dict) -> bool:
    return bool(row.get("_builtin_creative")) and type(row.get("page")) is int


def _is_builtin_business(row: dict) -> bool:
    return bool(row.get("_builtin_business")) and type(row.get("page")) is int


def _silhouette_contour(row: dict) -> tuple[str, str] | None:
    if _is_builtin_studio(row):
        return _STUDIO_CONTOURS.get(row["page"])
    if _is_builtin_creative(row):
        return _CREATIVE_CONTOURS.get(row["page"])
    if _is_builtin_business(row):
        return _BUSINESS_CONTOURS.get(row["page"])
    return None


def _study_roles(row: dict) -> tuple[str, ...] | None:
    if _is_builtin_studio(row):
        return _STUDIO_ROLES.get(row["page"])
    if _is_builtin_creative(row):
        return _CREATIVE_ROLES.get(row["page"])
    if _is_builtin_business(row):
        return _BUSINESS_ROLES.get(row["page"])
    return None


def _study_tone(row: dict) -> str | None:
    if not _silhouette_contour(row):
        return None
    if _is_builtin_studio(row):
        return "restrained" if row["page"] in _RESTRAINED_STUDIO_PAGES else "expressive"
    if _is_builtin_creative(row):
        return "restrained" if row["page"] in _RESTRAINED_CREATIVE_PAGES else "expressive"
    if _is_builtin_business(row):
        return "restrained" if row["page"] in _RESTRAINED_BUSINESS_PAGES else "expressive"
    return None


def _normalize_roles(role: str | Collection[str] | None) -> tuple[str, ...]:
    """Validate and deduplicate one or more page roles while preserving order."""
    if role is None:
        return ()
    items = (role,) if isinstance(role, str) else tuple(role)
    seen: list[str] = []
    for item in items:
        if item not in _PAGE_ROLES:
            raise ValueError(f"Choose a page role from {', '.join(_PAGE_ROLES)}")
        if item not in seen:
            seen.append(item)
    return tuple(seen)


def _matches_role(row: dict, role: str | Collection[str] | None) -> bool:
    roles_filter = _normalize_roles(role)
    if not roles_filter:
        return True
    roles = _study_roles(row)
    if roles is not None:
        return any(r in roles for r in roles_filter)
    # Uncurated business/creative/local rows were filtered as content layouts.
    return "content" in roles_filter


def _matches_tone(row: dict, tone: str | None) -> bool:
    if tone is None:
        return True
    row_tone = _study_tone(row)
    if tone == "expressive":
        return row_tone == "expressive"
    # Restrained filters reject expressive silhouettes while keeping restrained silhouettes and neutral data layouts.
    return row_tone != "expressive"


def _is_flexible_study(row: dict) -> bool:
    if _is_builtin_studio(row):
        return row["page"] in _FLEXIBLE_STUDIO_PAGES
    if _is_builtin_creative(row):
        return row["page"] in _FLEXIBLE_CREATIVE_PAGES
    return False


def _canonical_handle_key(item: str) -> str:
    """Normalize equivalent study handles ('C34', 'C034', 'creative:34', 'creative.regions.json:34')."""
    text = item.strip()
    match = re.fullmatch(r"([bc])0*(\d+)", text, re.IGNORECASE)
    if match:
        prefix = "business" if match.group(1).upper() == "B" else "creative"
        return f"{prefix}:{int(match.group(2))}"
    if ":" in text:
        name, _, page = text.partition(":")
        stem = Path(name).name.removesuffix(".regions.json")
        if page.isdigit():
            return f"{stem}:{int(page)}"
        return f"{stem}:{page}"
    return text


def _row_exclude_key(row: dict) -> str | None:
    catalog = row.get("catalog")
    page = row.get("page")
    if catalog and type(page) is int:
        stem = Path(str(catalog)).name.removesuffix(".regions.json")
        if stem:
            return f"{stem}:{page}"
    handle = _study_handle(row)
    return _canonical_handle_key(handle) if handle else None


def _parse_excludes(groups: list[list[str]] | None) -> set[str]:
    """Normalize excluded study handles across repeated flags, spaces, and commas."""
    excluded: set[str] = set()
    for group in groups or ():
        for raw in group:
            for item in re.split(r"[\s,]+", raw.strip()):
                if item:
                    excluded.add(_canonical_handle_key(item))
    return excluded


def _study_handle(row) -> str | None:
    """Return the shortest safe Slide.study() handle when unambiguous, else None for external paths."""
    if row.get("study_id"):
        return row["study_id"]
    catalog = row.get("catalog")
    page = row.get("page")
    if catalog and type(page) is int:
        cat_str = str(catalog)
        cat_path = Path(cat_str)
        # Never synthesize a colliding bare handle ('studio:307') for an explicit external file path.
        if cat_path.is_absolute() and not (
            _is_builtin_studio(row) or _is_builtin_creative(row) or _is_builtin_business(row)
        ):
            return None
        stem = cat_path.name.removesuffix(".regions.json")
        if stem:
            return f"{stem}:{page}"
    return None


def _study_label(row: dict) -> str:
    """Identify a preview or placed study without disclosing an external catalog path."""
    handle = _study_handle(row)
    if not handle:
        stem = Path(str(row.get("catalog", ""))).stem.removesuffix(".regions")
        handle = f"{stem}:{row['page']}" if stem else str(row["page"])
    return handle.replace("%", "%25").replace(",", "%2C")


def _study_prerequisites(row, photo_inputs: int | None) -> tuple[list[str], str | None]:
    """Surface material prerequisites and high-leverage local authoring tools before sourcing."""
    cue = (row.get("cue") or "").lower()
    family = row.get("family")
    job = row.get("job")
    needs: list[str] = []
    if family in ("breakout", "reveal") or "cutout" in cue or "foreground" in cue:
        needs.append(
            "transparent foreground PNG (prepare studio-backdrop photo via image_treat.py --cutout studio --cutout-trim, "
            "transparent AI sheet via slice_images.py, or registered RGBA layer via image_layers.py)"
        )
    if row.get("panorama"):
        needs.append("one wide high-res scene spanning all windows continuously")
    if row.get("picture_sources"):
        needs.append("same source reused across index and enlarged crop (or PhotoView.detail() zoom)")
    if job == "device" or ("screen" in cue and family == "breakout"):
        needs.append("crisp upright screen capture kept separate from outer housing")

    tool_hint: str | None = None
    if job == "inspect" or (family == "focus" and not row.get("panorama")):
        tool_hint = "g.photo_view(box, file).detail(g2, inset, region) for overview-to-zoom callouts with leader lines"
    elif job == "device":
        tool_hint = "g.device_frame(x, y, w, h, file, kind='laptop|browser|phone|tablet') for exact screen registration; chain .detail() for UI zoom"
    elif family in ("breakout", "reveal"):
        tool_hint = "layer background first, then transparent foreground PNG so the subject crosses text or window edges"
    elif job == "compare" and photo_inputs == 1:
        tool_hint = "g.photo_view(box, file).variant(g2, box2, marks=...) to compare two states from one viewpoint"
    return needs, tool_hint


def _row_framing(row: dict, frame=None, aspects=None) -> dict | None:
    """Compute objective framing metrics for a shortlisted/selected study row."""
    pictures = _picture_order(row)
    if not pictures:
        return None
    cw, ch = _picture_frame(row, frame)
    all_boxes = catalog_regions([row], row["page"], (0, 0, cw, ch))
    keys = [f"picture-{slot[0]}" for slot in pictures]
    selected_boxes = {k: all_boxes[k] for k in keys if k in all_boxes}
    if not selected_boxes:
        return None
    clips = catalog_clips([row], row["page"], selected_boxes)
    source_aspect = aspects[0] if aspects and len(aspects) == 1 else None
    from photo_layout import study_framing

    return study_framing(
        [selected_boxes[k] for k in keys if k in selected_boxes],
        [clips.get(k) for k in keys if k in selected_boxes],
        source_aspect=source_aspect,
    )


def _study_info(row):
    """Describe the visible design separately from the number of embedded picture objects."""
    info = {k: row[k] for k in ("family", "cue", "panorama", "picture_sources") if k in row}
    handle = _study_handle(row)
    if handle:
        info["handle"] = handle
    contour = _silhouette_contour(row)
    if contour:
        info["contour"] = contour[0]
    tone = _study_tone(row)
    if tone:
        info["tone"] = tone
    roles = _study_roles(row)
    if roles:
        info["roles"] = list(roles)
    if _is_flexible_study(row):
        info["flexible"] = True
    if _is_builtin_studio(row) and row["page"] in _FOLDED_CAUTION_PAGES:
        info["caution"] = _FOLDED_CAUTION
    if "_method_order" in row:
        info.update({k: row[k] for k in ("method", "study_id", "study_group", "featured", "boundary_case",
                                        "foreground_slots") if k in row})
        windows = _windows(row, "picture")
        info["picture_regions"] = len(windows)
        pairs = _overlapping_pairs(windows)
        if pairs:
            info["overlapping_pairs"] = pairs
    photo_inputs = _photo_inputs(row, len(_principal_pictures(row)))
    info["photo_inputs"] = photo_inputs
    needs, tool_hint = _study_prerequisites(row, photo_inputs)
    if needs:
        info["asset_needs"] = needs
    if tool_hint:
        info["tool_hint"] = tool_hint
    return info


def _motion_info(row):
    """Add motion-specific binding hints only to explicit motion queries."""
    slots, active = _motion_slots(row)
    info = _study_info(row)
    if row.get("picture_sources"):
        required = f"{info['photo_inputs']} photos for {len(slots)} instances"
        hint = "study.photos(files, ids=instance_ids) with a distinct id for each window"
    else:
        required = f"{len(slots)} independent photos with stable ids"
        hint = f"study.cycle(items, step=step, active_slot={active})"
        extra = [n for n, *_ in _picture_order(row) if n not in slots]
        if extra:
            hint += f", then study.photos(foreground, group='foreground', slots={extra})"
    return dict(info, motion=row["motion"]["kind"], main_slots=slots, active_slot=active,
                asset_needs=[required, *info.get("asset_needs", [])],
                tool_hint=f"{hint}. Pair explicit ids with animation_config.py morph-pairs.")


def _shortlist(matches, rank, *, max_aspect_gap: float = 0.35):
    """Select up to 3 studies with group-level competition per tier and studio family diversity."""
    def _sort_key(item):
        score, pair = item
        return (score, 0 if _is_builtin_studio(pair[0]) else 1, pair[0]["page"])

    scored = sorted(((rank(pair), pair) for pair in matches), key=_sort_key)
    result = []
    seen_groups: set[str] = set()
    seen_families: set[str] = set()
    has_studio = False

    def _pick_from(pool: list) -> None:
        nonlocal has_studio
        remaining = list(pool)
        while remaining and len(result) < 3:
            best_rank, best_match = remaining[0]
            chosen_idx = 0
            best_row = best_match[0]
            best_family = best_row.get("family")
            dup_family = best_family is not None and best_family in seen_families
            # On exact rank ties spanning both indexed catalogs and family-tagged studio studies,
            # reserve one slot for an unseen studio family instead of losing solely to page-number order.
            surface_studio = (
                not dup_family
                and best_family is None
                and not has_studio
                and len(result) >= 1
            )
            if dup_family or surface_studio:
                best_kept = -best_rank[7]
                for idx, (cand_rank, cand_match) in enumerate(remaining[1:], 1):
                    cand_row = cand_match[0]
                    cand_family = cand_row.get("family")
                    if surface_studio:
                        if cand_rank != best_rank:
                            break
                        if cand_family is None or cand_family in seen_families:
                            continue
                        chosen_idx = idx
                        break
                    # dup_family: allow replacing a duplicate studio family within close aspect fit (<= 0.10).
                    if cand_rank[:7] != best_rank[:7]:
                        break
                    cand_kept = -cand_rank[7]
                    if cand_rank != best_rank and (best_kept - cand_kept > 0.10 or cand_rank[9:] != best_rank[9:]):
                        continue
                    if cand_family is not None and cand_family in seen_families:
                        continue
                    chosen_idx = idx
                    break
            _, chosen = remaining.pop(chosen_idx)
            row = chosen[0]
            if row.get("study_group"):
                seen_groups.add(row["study_group"])
            if row.get("family"):
                seen_families.add(row["family"])
                has_studio = True
            result.append(chosen)

    # Tier by (no_photos, reserve clearance) so photo-bearing and reserve-clear studies always beat
    # zero-photo or colliding alternatives. Within each tier, each study_group submits its single
    # best-ranked variant first; same-group or severely-cropped variants backfill only when <3 distinct
    # groups exist in that tier.
    for _, tier_iter in groupby(scored, key=lambda x: x[0][:2]):
        tier = list(tier_iter)
        tier_groups: set[str] = set()
        distinct = []
        spillover = []
        leader_kept = -tier[0][0][7]
        for item in tier:
            grp = item[1][0].get("study_group")
            item_kept = -item[0][7]
            severe_crop = leader_kept > 0 and (leader_kept - item_kept) > max_aspect_gap
            if grp is None:
                (spillover if severe_crop else distinct).append(item)
            elif grp not in seen_groups and grp not in tier_groups:
                tier_groups.add(grp)
                (spillover if severe_crop else distinct).append(item)
            else:
                spillover.append(item)
        _pick_from(distinct)
        if len(result) < 3 and spillover:
            spillover.sort(key=_sort_key)
            _pick_from(spillover)
        if len(result) == 3:
            break
    return result


def _validate_reserve(reserve):
    if reserve is not None:
        x, y, w, h = reserve
        if not (0 <= x < x+w <= 1 and 0 <= y < y+h <= 1):
            raise ValueError("Use fractional X Y W H entirely inside the working area for --reserve")


def reference_candidates(catalog: list[dict], job: str, items: int, images: int | None, *,
                         reserve: tuple[float, float, float, float] | None = None,
                         technique: str | None = None, aspects=None, frame=None, reorder=False,
                         family: str | None = None, method: str | None = None,
                         role: str | Collection[str] | None = None,
                         tone: str | None = None,
                         exclude: Collection[str] = (),
                         featured_only: bool = True) -> list[dict]:
    """Prefer a known relationship and item count. Zero available photos does not veto sourcing."""
    _validate_reserve(reserve)
    roles_filter = _normalize_roles(role)
    if tone is not None and tone not in _SILHOUETTE_TONES:
        raise ValueError(f"Choose a silhouette tone from {', '.join(_SILHOUETTE_TONES)}")
    if reorder and aspects is None:
        raise ValueError("Supply picture aspects to allow reordering")
    if aspects is not None and images not in (None, len(aspects)):
        raise ValueError("Match the number of picture aspects to the image count")
    excluded = {_canonical_handle_key(h) for h in exclude if h}
    use_featured = featured_only and not method

    def rank(match):
        row, plan = match
        n = row["items"]
        # One view per item is a useful hint for peer/sequence studies. Grouped
        # evidence, charts and processes can have many views per semantic unit.
        windows = _picture_windows(row)
        raw_count = len(_principal_pictures(row)) if row.get("regions") else row["images"]
        inputs = _photo_inputs(row, raw_count)
        no_photos = 1 if (images and inputs == 0) else 0
        clearance = _clearance(row, reserve, frame)
        items_mismatch = 1 if (n is not None and n != items) else 0
        items_delta = abs((n or items) - items)
        img_delta = abs(inputs - images) if images else 0
        n_unlabelled = 1 if n is None else 0
        fit = 0
        if n is None and job in {"sequence", "collection", "team", "proof", "partners"}:
            fit = abs(windows - items) if windows else math.inf
        direct = (
            technique in _linked_treatments(row)
            if (technique and technique in _PICTURE_STYLES and images != 0)
            else False
        )
        kept = plan["box_retained"] if plan else [0]
        # A full-bleed underlay can score a perfect rectangular fit with no usable cuts.
        backdrop = 1 if (family == "panorama" and not row.get("panorama")) else 0
        # Prefer a complete study when a foreground-only selection fits equally well.
        foreground = 1 if ("foreground_slots" in row and row["picture_slots"] == row["foreground_slots"]) else 0
        return (
            no_photos,
            clearance,
            items_mismatch,
            items_delta,
            img_delta,
            not direct,
            backdrop,
            -min(kept),
            -sum(kept),
            n_unlabelled,
            fit,
            foreground,
        )

    matches = []
    for row in catalog:
        if excluded and _row_exclude_key(row) in excluded:
            continue
        if use_featured and "_method_order" in row and not row.get("featured"):
            continue
        if roles_filter and not _matches_role(row, roles_filter):
            continue
        if tone and not _matches_tone(row, tone):
            continue
        if method and row.get("method") != method:
            continue
        if family and row.get("family") != family:
            continue
        if row["job"] != job or (technique and technique not in row.get("design", {}).get("treatments", {})):
            continue
        row = _for_inputs(row, len(aspects) if aspects is not None else images)
        plan = None
        if aspects is not None:
            plan = catalog_picture_fit(row, aspects, frame=frame, reorder=reorder)
            if plan is None:
                continue
        matches.append((row, plan))
    out = []
    for row, plan in _shortlist(matches, rank):
        entry = dict(
            catalog=row.get("catalog"), page=row["page"], items=row["items"],
            images=row["images"], picture_windows=_picture_windows(row), charts=row["charts"],
            layout=_layout_summary(row, frame), **_study_info(row),
            **({"binding": plan} if plan else {}),
            treatments=list(row.get("design", {}).get("treatments", {})),
            picture_treatments=_linked_treatments(row),
            effects=[name for name in ("scene3d", "reflection", "softEdge", "prstTxWarp", "custGeom")
                     if name in row["objects"] and (name != "prstTxWarp" or "design" not in row or
                                                   "warped-type" in row["design"].get("treatments", {}))],
        )
        if _silhouette_contour(row) or row.get("clips"):
            framing = _row_framing(row, frame, aspects)
            if framing:
                entry["framing"] = framing
        out.append(entry)
    return out


DEFAULT_SAMPLE_COUNT = 9
_DEFAULT_SAMPLE = object()


def _requires_transparent_foreground(row: dict) -> bool:
    """Return True when a study requires an extra transparent cutout/foreground asset."""
    cue = (row.get("cue") or "").lower()
    return row.get("family") in ("breakout", "reveal") or "cutout" in cue or "foreground" in cue


def sample_studio_studies(
    catalog: list[dict],
    count: int = DEFAULT_SAMPLE_COUNT,
    *,
    images: int | None = None,
    family: str | None = None,
    role: str | Collection[str] | None = None,
    tone: str | None = None,
    aspects=None,
    frame=None,
    reorder: bool = False,
    reserve: tuple[float, float, float, float] | None = None,
    technique: str | None = None,
    exclude: Collection[str] = (),
    seed: int | None = None,
) -> list[tuple[dict, dict | None, str | None]]:
    """Sample up to `count` sculpted silhouettes across distinct contour buckets and framing modes.

    Returns tuples of `(row, binding_or_None, adapt_note_or_None)`.
    """
    if type(count) is not int or count < 1:
        raise ValueError("Choose a positive integer for --sample")
    if images is not None and (type(images) is not int or images < 0):
        raise ValueError("Use a nonnegative photo count for --images")
    if reorder and aspects is None:
        raise ValueError("Supply picture aspects to allow reordering")
    if aspects is not None and images not in (None, len(aspects)):
        raise ValueError("Match the number of picture aspects to the image count")
    roles_filter = _normalize_roles(role)
    if tone is not None and tone not in _SILHOUETTE_TONES:
        raise ValueError(f"Choose a silhouette tone from {', '.join(_SILHOUETTE_TONES)}")
    _validate_reserve(reserve)

    excluded = {_canonical_handle_key(h) for h in exclude if h}
    rng = random.Random(seed)
    target_images = len(aspects) if aspects is not None else images

    # Prefer trusted shipped silhouettes (built-in studio + curated creative/business gems) when present;
    # fall back to all catalog rows only when the caller passed a custom non-builtin --catalog.
    builtin_pool = [
        r for r in catalog
        if _is_builtin_studio(r)
        or (_is_builtin_creative(r) and r["page"] in _CREATIVE_CONTOURS)
        or (_is_builtin_business(r) and r["page"] in _BUSINESS_CONTOURS)
    ]
    using_builtin = bool(builtin_pool)
    raw_pool = builtin_pool if using_builtin else list(catalog)

    pool: list[dict] = []
    for r in raw_pool:
        if excluded and _row_exclude_key(r) in excluded:
            continue
        if roles_filter and not _matches_role(r, roles_filter):
            continue
        if tone and _study_tone(r) != tone:
            continue
        if family and r.get("family") != family:
            continue
        if technique and technique not in r.get("design", {}).get("treatments", {}):
            continue
        pool.append(_for_inputs(r, target_images))

    def bucket_of(row: dict) -> str:
        contour = _silhouette_contour(row)
        if contour:
            return contour[1]
        return row.get("family") or row.get("job") or "other"

    allow_specialized = any(rn in ("toc", "content") for rn in roles_filter)

    def is_eligible(row: dict) -> bool:
        if using_builtin:
            contour = _silhouette_contour(row)
            if not contour or not row.get("clips"):
                return False
            if contour[1] == "folded-ribbon":
                return False
            # Diagram/timeline hubs belong to --role toc/content, not generic cover/section draws.
            if not allow_specialized and _is_builtin_studio(row) and row["page"] in _SPECIALIZED_SAMPLE_SKIP:
                return False
            if not family:
                if row.get("family") in ("breakout", "reveal", "lettering") or row.get("job") == "device":
                    return False
                if contour[1] in ("breakout-layer", "lettering-overlay", "focus-overlap"):
                    return False
                if contour[1] == "diagram-hub" and not allow_specialized:
                    return False
        return True

    eligible = [r for r in pool if is_eligible(r)]

    # Build compatibility tiers — vetted flexible multi-window panoramas compete in tier1 for single-photo
    # queries so one native panorama cannot monopolize the pool; multi-photo adaptations remain in tier2.
    tier1: list[tuple[dict, dict | None, str | None]] = []
    tier2: list[tuple[dict, dict | None, str | None]] = []
    open_max = 8 if any(rn in ("cover", "ending", "toc") for rn in roles_filter) else 6
    for r in eligible:
        pw = _picture_windows(r) or 0
        pi = _photo_inputs(r, pw)
        flex = _is_flexible_study(r)
        demote_cutout = not family and _requires_transparent_foreground(r)
        primary_tier = tier2 if demote_cutout else tier1
        if aspects is not None:
            plan = catalog_picture_fit(r, aspects, frame=frame, reorder=reorder)
            if plan is not None:
                primary_tier.append((r, plan, None))
            elif flex and len(aspects) == 1 and pw > 1:
                pano_plan = catalog_picture_fit(dict(r, panorama=True), aspects, frame=frame, reorder=reorder)
                note = (
                    f"flexible 1..{pw} study: use panorama=True (1 photo) or slot_groups=[[...], ...] "
                    "for 1 photo"
                )
                primary_tier.append((r, pano_plan, note))
            elif flex and 1 <= len(aspects) <= pw:
                note = (
                    f"flexible 1..{pw} study: use panorama=True (1 photo) or slot_groups=[[...], ...] "
                    f"for {len(aspects)} photos"
                )
                tier2.append((r, None, note))
        elif target_images is not None and target_images > 0:
            if pi == target_images:
                primary_tier.append((r, None, None))
            elif flex and target_images == 1 and pw > 1:
                note = (
                    f"flexible 1..{pw} study: use panorama=True (1 photo) or slot_groups=[[...], ...] "
                    "for 1 photo"
                )
                primary_tier.append((r, None, note))
            elif flex and 1 <= target_images <= pw:
                note = (
                    f"flexible 1..{pw} study: use panorama=True (1 photo) or slot_groups=[[...], ...] "
                    f"for {target_images} photos"
                )
                tier2.append((r, None, note))
        else:
            if 1 <= pi <= open_max:
                primary_tier.append((r, None, None))
            else:
                tier2.append((r, None, None))

    picked_with_tier: list[tuple[int, tuple[dict, dict | None, str | None]]] = []
    picked_ids: set[int] = set()
    used_buckets: set[str] = set()

    prefer_linked_fx = bool(technique and technique in _PICTURE_STYLES and target_images != 0)

    def _item_score(item: tuple[dict, dict | None, str | None]) -> tuple[int, int, float]:
        return (
            _clearance(item[0], reserve, frame),
            0 if (not prefer_linked_fx or technique in _linked_treatments(item[0])) else 1,
            -(min(item[1]["box_retained"]) if item[1] else 0.0),
        )

    def _order_candidates(items: list[tuple[dict, dict | None, str | None]]) -> list[tuple[dict, dict | None, str | None]]:
        # Respect --reserve clearance, usable linked picture treatments, and aspect fit,
        # while shuffling ties so repeated runs stay fresh.
        shuffled = list(items)
        rng.shuffle(shuffled)
        if reserve is None and aspects is None and not prefer_linked_fx:
            return shuffled
        return sorted(shuffled, key=_item_score)

    def _take(tier_idx: int, item: tuple[dict, dict | None, str | None]) -> None:
        picked_with_tier.append((tier_idx, item))
        picked_ids.add(id(item[0]))
        used_buckets.add(bucket_of(item[0]))

    mix_tones = tone is None and count >= 2 and any(rn in ("cover", "section", "ending") for rn in roles_filter)

    def pick_from(candidates: list[tuple[dict, dict | None, str | None]], *, tier_idx: int, unique_bucket: bool) -> None:
        if len(picked_with_tier) >= count or not candidates:
            return
        remaining = [c for c in candidates if id(c[0]) not in picked_ids]
        if not remaining:
            return
        # For single-photo draws with >=2 picks (outside content-only mode), surface BOTH an unbroken
        # single-window opening and a multi-window aperture when both exist at the best clearance tier.
        if unique_bucket and not picked_with_tier and count >= 2 and target_images == 1 and roles_filter != ("content",):
            intact = _order_candidates([c for c in remaining if (_picture_windows(c[0]) or 0) == 1])
            segmented = _order_candidates([c for c in remaining if (_picture_windows(c[0]) or 0) > 1])
            if intact and segmented and _clearance(intact[0][0], reserve, frame) == _clearance(segmented[0][0], reserve, frame):
                first_pick = intact[0]
                _take(tier_idx, first_pick)
                seg_pool = [c for c in segmented if bucket_of(c[0]) not in used_buckets] or segmented
                if mix_tones and count == 2:
                    first_tone = _study_tone(first_pick[0])
                    alt_tone = [c for c in seg_pool if _study_tone(c[0]) != first_tone]
                    if alt_tone:
                        seg_pool = alt_tone
                _take(tier_idx, seg_pool[0])
                remaining = [c for c in remaining if id(c[0]) not in picked_ids]
                if len(picked_with_tier) >= count or not remaining:
                    return

        # For cover/section/ending draws with no explicit --tone, surface at least one restrained
        # architectural contour alongside an expressive one when both exist at the best clearance tier.
        if unique_bucket and mix_tones:
            seen_tones = {_study_tone(r) for _, (r, _, _) in picked_with_tier}
            best_clear = min(_clearance(c[0], reserve, frame) for c in remaining)
            for want_tone in ("restrained", "expressive"):
                if len(picked_with_tier) >= count or want_tone in seen_tones:
                    continue
                tone_cands = _order_candidates([
                    c for c in remaining
                    if _study_tone(c[0]) == want_tone and _clearance(c[0], reserve, frame) == best_clear
                ])
                if not tone_cands:
                    continue
                unseen = [c for c in tone_cands if bucket_of(c[0]) not in used_buckets]
                _take(tier_idx, unseen[0] if unseen else tone_cands[0])
                seen_tones.add(want_tone)
                remaining = [c for c in remaining if id(c[0]) not in picked_ids]
                if not remaining:
                    return

        # Ensure shipped studio silhouettes are not crowded out by featured creative/business entries
        # on small --sample draws, while capping the floor below the anti-monopoly threshold when
        # the filtered studio pool is very small (e.g. <=2 single-photo restrained silhouettes).
        if unique_bucket and using_builtin and count >= 3:
            best_clear = min(_clearance(c[0], reserve, frame) for c in remaining)
            studio_cands = _order_candidates([
                c for c in remaining
                if _is_builtin_studio(c[0]) and _clearance(c[0], reserve, frame) == best_clear
            ])
            seen_studio = sum(1 for _, (r, _, _) in picked_with_tier if _is_builtin_studio(r))
            total_studio_at_best = seen_studio + len(studio_cands)
            target_studio = min(2, count // 2, (total_studio_at_best - 1) // 2)
            if seen_studio < target_studio:
                for cand in studio_cands:
                    if len(picked_with_tier) >= count or seen_studio >= target_studio:
                        break
                    if id(cand[0]) in picked_ids or bucket_of(cand[0]) in used_buckets:
                        continue
                    _take(tier_idx, cand)
                    seen_studio += 1
                if seen_studio < target_studio and len(picked_with_tier) < count:
                    for cand in studio_cands:
                        if len(picked_with_tier) >= count or seen_studio >= target_studio:
                            break
                        if id(cand[0]) in picked_ids:
                            continue
                        _take(tier_idx, cand)
                        seen_studio += 1
                remaining = [c for c in remaining if id(c[0]) not in picked_ids]
                if len(picked_with_tier) >= count or not remaining:
                    return

        # Candidate-weighted bucket fill: iterate the shuffled candidate order directly so small
        # buckets do not receive disproportionate fixed slots relative to larger visual pools.
        for item in _order_candidates(remaining):
            if len(picked_with_tier) >= count:
                break
            if id(item[0]) in picked_ids:
                continue
            if unique_bucket and bucket_of(item[0]) in used_buckets:
                continue
            _take(tier_idx, item)

    # Exhaust exact-match tier1 completely before dipping into flexible-adaptation tier2.
    pick_from(tier1, tier_idx=0, unique_bucket=True)
    pick_from(tier1, tier_idx=0, unique_bucket=False)
    pick_from(tier2, tier_idx=1, unique_bucket=True)
    pick_from(tier2, tier_idx=1, unique_bucket=False)

    # Shuffle presentation order within equal rank tiers so no structural category pins slot #1.
    rng.shuffle(picked_with_tier)
    if reserve is None and aspects is None and not prefer_linked_fx:
        picked_with_tier.sort(key=lambda pair: pair[0])
    else:
        picked_with_tier.sort(key=lambda pair: (
            pair[0],
            _clearance(pair[1][0], reserve, frame),
            0 if (not prefer_linked_fx or technique in _linked_treatments(pair[1][0])) else 1,
            -round(min(pair[1][1]["box_retained"]), 2) if pair[1][1] else 0.0,
        ))
    return [item for _, item in picked_with_tier]


def read_catalog(path: Path, *, absolute: bool = False) -> list[dict]:
    """Keep numeric study data separate from the private bank and all slide content."""
    resolved = path.resolve()
    if path.suffix.lower() != ".json" or resolved.suffix.lower() != ".json":
        raise ValueError("Supply a JSON study catalog, not a presentation or bank")
    rows = json.loads(resolved.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Use a nonempty list produced by layout_bank.py learn or catalog")
    pages = set()
    for row in rows:
        if (not isinstance(row, dict) or row.get("job") not in RECIPES or not isinstance(row.get("objects"), dict)
                or any(type(row.get(k)) is not int or row[k] < 0 for k in ("page", "images", "charts"))
                or row["page"] < 1 or row["page"] in pages
                or (row.get("items") is not None and (type(row["items"]) is not int or row["items"] < 1))):
            raise ValueError(f"Invalid composition study in {path.name}")
        page = row["page"]
        pages.add(page)
        design = row.get("design", {})
        if not isinstance(design, dict) or not isinstance(design.get("treatments", {}), dict):
            raise ValueError(f"Invalid treatment study in {path.name}")
        if not isinstance(row.get("regions"), list) or not row["regions"]:
            raise ValueError(f"Invalid regions list in {path.name}")
        # Reject unusable geometry and links before a local file can shadow a working study.
        try:
            if "family" in row and row["family"] not in _FAMILIES:
                raise ValueError("Choose a known composition family")
            if "cue" in row and (not isinstance(row["cue"], str) or not row["cue"].isprintable()
                                 or not row["cue"].strip() or len(row["cue"]) > 160):
                raise ValueError("Use one short, content-free description")
            if type(row.get("panorama", False)) is not bool:
                raise ValueError("Use a boolean for panorama")
            windows = _principal_pictures(row)
            if row.get("panorama") and len({s[1:] for s in windows}) < 2:
                raise ValueError("A panorama needs multiple distinct windows")
            if "motion" in row:
                motion = row["motion"]
                if row.get("panorama") or not isinstance(motion, dict) or motion.get("kind") not in _MOTION_KINDS:
                    raise ValueError("Choose a known motion kind on a non-panorama study")
                _motion_slots(row)
            if "picture_sources" in row:
                indices = row["picture_sources"]
                if (row.get("panorama") or "picture_slots" not in row or not isinstance(indices, list)
                        or len(indices) != len(windows) or any(type(i) is not int for i in indices)
                        or sorted(set(indices)) != list(range(1, len(set(indices)) + 1))):
                    raise ValueError("Number the independent sources from 1 for each selected window")
            _picture_frame(row, None)
            boxes = catalog_regions([row], page, (0, 0, 1000, 1000))
            clips = catalog_clips([row], page, boxes)
            if clips.keys() != row.get("clips", {}).keys() or not all(clips.values()):
                raise ValueError("Use contours for existing picture windows")
            catalog_picture_styles([row], page)
        except (AttributeError, TypeError, KeyError, ValueError, ArithmeticError) as exc:
            raise ValueError(f"Invalid composition study on page {page} in {path.name}") from exc
        row.setdefault("items", None)
        # Method and built-in origin flags belong to shipped files only, never same-named overrides.
        for key in ("_method_order", "_method_guide", "method", "study_group", "study_id",
                    "featured", "boundary_case", "foreground_slots", "_builtin_studio", "_builtin_creative",
                    "_builtin_business", "_sampled"):
            row.pop(key, None)
        row["catalog"] = str(resolved) if absolute else path.name
    attach_methods(resolved, rows)
    builtin_root = _BUILTIN_STUDIES.resolve()
    if resolved == builtin_root / "studio.regions.json":
        for row in rows:
            row["_builtin_studio"] = True
    elif resolved == builtin_root / "creative.regions.json":
        for row in rows:
            row["_builtin_creative"] = True
    elif resolved == builtin_root / "business.regions.json":
        for row in rows:
            row["_builtin_business"] = True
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
    for role, u, v, a, b in _checked_regions(row):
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
        if isinstance(path, dict):
            from pptx_ooxml.layout_bank import round_rect_commands

            path = round_rect_commands(path)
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


def catalog_picture_styles(catalog: list[dict], page: int, *, techniques=None, scale: float = 1) -> dict:
    """Map only treatments on the original picture objects to independent Group.photo options."""
    row = _study(catalog, page)
    if isinstance(techniques, str):
        techniques = [techniques]
    selected = _PICTURE_STYLES if techniques is None else set(techniques)
    if selected - _PICTURE_STYLES:
        raise ValueError(f"Choose picture treatments from {sorted(_PICTURE_STYLES)}")
    if type(scale) not in (int, float) or not math.isfinite(scale) or scale <= 0:
        raise ValueError("Use a positive finite size multiplier")
    links = row.get("picture_ids", {})
    count = sum(r[0] == "picture" for r in row["regions"])
    keys = {f"picture-{i + 1}" for i in range(count)}
    if (not isinstance(links, dict) or links.keys() - keys
            or any(type(n) is not int or n < 0 for n in links.values())
            or len(links) != len(set(links.values()))):
        raise ValueError("Use distinct object numbers for existing picture windows")
    index = {n: key for key, n in links.items()}
    options = {}
    for name, objects, key, value in _picture_layers(row, selected, scale):
        for obj in objects:
            if type(obj) is not int or obj not in index:
                continue
            slot = options.setdefault(index[obj], {})
            dest = slot if key == "opacity" else slot.setdefault("effects", {})
            if key in dest and dest[key] != value:
                raise ValueError(f"Conflicting {name} declarations for {index[obj]}")
            dest[key] = value.copy() if isinstance(value, dict) else value
    return options


@dataclass
class StudySlot:
    """An editable frame with its original catalog key and optional Group.photo overrides."""

    key: str
    box: Rect | Frame
    options: dict = field(default_factory=dict)


@dataclass
class StudyCycle:
    """Return the active item and aligned playback targets in selected window order."""

    active: dict
    targets: tuple[tuple[Group, Rect], ...]
    ids: tuple[str, ...]
    files: tuple[str | Path, ...]


_STUDY_SHORTHAND_RE = re.compile(r"^(?:([BC])(\d+)|([A-Za-z0-9._-]+):(\d+))$")
_SHORTHAND_CATALOGS = {"B": "business.regions.json", "C": "creative.regions.json"}


def _resolve_study_ref(catalog: str | Path, page: int | None) -> tuple[str | Path, int]:
    """Accept (catalog, page=N) or a preview handle such as 'studio:307', 'C077', or 'B485'."""
    if isinstance(catalog, str):
        match = _STUDY_SHORTHAND_RE.fullmatch(catalog.strip())
        if match and not Path(catalog).is_file():
            if page is not None:
                raise ValueError("Pass either a study handle like 'studio:307' or catalog with page=N, not both")
            prefix, p_num, name, n_num = match.groups()
            catalog = _SHORTHAND_CATALOGS[prefix] if prefix else (
                name if name.endswith(".regions.json") else f"{name}.regions.json"
            )
            page = int(p_num or n_num)
    if type(page) is not int or page < 1:
        raise ValueError("Choose a positive catalog page number (or a handle like 'studio:307' / 'C077')")
    return catalog, page


class CompositionStudy:
    """Bind a content-free catalog page to a slide. Keep reading order separate from paint order."""

    def __init__(self, slide: Slide, catalog: str | Path, *, page: int | None = None,
                 frame: Rect | Frame | None = None) -> None:
        from svg_slide import Rect

        catalog, page = _resolve_study_ref(catalog, page)
        if frame is None:
            frame = slide.canvas
        row = _study(load_study(catalog), page)
        self._slide, self._page, self._catalog = slide, page, [row]
        self.handle = _study_label(row)
        self.panorama = row.get("panorama", False)
        self.cue = row.get("cue")
        self.family = row.get("family")
        self.method = row.get("method")
        self.study_group = row.get("study_group")
        self.foreground_slots = row.get("foreground_slots")
        self.photo_inputs = _study_info(row)["photo_inputs"]
        boxes = catalog_regions(self._catalog, page, tuple(frame))
        self.slots = {key: StudySlot(key, Rect(*box)) for key, box in boxes.items()}
        self.pictures = [self.slots[f"picture-{i}"] for i, *_ in _picture_order(row)]
        self.texts = [self.slots[f"text-{i}"] for i, *_ in _reading_order(_windows(row, "text"))]

    def clip(self, slot: int | str) -> str | None:
        """Return a slide-space path or preset for the current slot box. A nonempty clip records study use."""
        key = f"picture-{slot}" if type(slot) is int else str(slot)
        if key not in self.slots or not key.startswith("picture-"):
            raise ValueError("Choose an existing picture slot number or 'picture-N' key")
        clip = catalog_clips(self._catalog, self._page, {key: self.slots[key].box}).get(key)
        if clip:
            self._slide._record_study(self.handle)
        return clip

    def cycle(self, items: Sequence[dict], *, step: int = 0, active_slot: int | None = None,
              slots: Sequence[int] | None = None, techniques: Sequence[str] = (), scale: float = 1,
              morph_staging: bool = False, **options) -> StudyCycle:
        """Shift independent photos left by step in reading order and paint this page.

        Supply one dict per main slot with id, file or image, optional focal or keep, and
        your own metadata. Use original picture numbers for slots and active_slot.
        Read state.active for copy and state.targets, state.ids, state.files in slot order.
        See composition_recall.py --motion for curated subsets and focus slots.
        """
        row = self._catalog[0]
        if self.panorama or row.get("picture_sources"):
            raise ValueError("Use study.photos for panorama or shared-source windows")
        main, focus = _motion_slots(row)
        if slots is None:
            slots = main
        elif (not isinstance(slots, Sequence) or len(slots) < 2
              or any(type(n) is not int or n not in main for n in slots) or len(set(slots)) != len(slots)):
            raise ValueError(f"Choose at least two distinct slots from {main}")
        if active_slot is None:
            active_slot = focus if focus in slots else slots[0]
        if type(active_slot) is not int or active_slot not in slots:
            raise ValueError(f"Choose an active_slot from {slots}")
        if type(step) is not int:
            raise ValueError("Use an integer step")
        if not isinstance(items, Sequence) or len(items) != len(slots):
            raise ValueError(f"Supply one item per selected picture slot ({len(slots)} items)")
        ordered = [items[(i + step) % len(items)] for i in range(len(slots))]
        bindings = []
        for n, item in zip(slots, ordered):
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
                raise ValueError("Supply each item as a dict with a stable group id")
            source = item.get("file", item.get("image"))
            if ("file" in item and "image" in item) or not isinstance(source, (str, Path)) or not str(source).strip():
                raise ValueError(f"Supply one file or image path for {item['id']}")
            slot = self.slots[f"picture-{n}"]
            settings = {**options, **slot.options}
            crop = {k: item[k] for k in ("focal", "keep") if item.get(k) is not None}
            if crop and (len(crop) > 1 or any(settings.get(k) is not None for k in ("focal", "keep", "crop"))):
                raise ValueError(f"Choose one focal, keep or crop for {item['id']} in {slot.key}")
            bindings.append((slot, source, {**settings, **crop}))
        ids = tuple(item["id"] for item in ordered)
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate id in cycle items. Supply a distinct group id per item")
        targets = self._paint_photos(bindings, None, ids, techniques, scale, morph_staging)
        return StudyCycle(active=ordered[slots.index(active_slot)], targets=targets, ids=ids,
                          files=tuple(source for _, source, _ in bindings))

    def photo(self, source: str | Path, *, group: str, slot: int | None = None, **options) -> tuple[Group, Rect]:
        """Place one photo in a numbered slot or the study's only main window."""
        if slot is None:
            if len(self.pictures) != 1:
                raise ValueError("Choose one picture slot with slot=N")
            slot = int(self.pictures[0].key.removeprefix("picture-"))
        return self.photos(source, group=group, slots=[slot], **options)[0]

    def photos(self, sources: str | Path | Sequence[str | Path], *, group: str | None = None,
               ids: Sequence[str] | None = None, slots: Sequence[int] | None = None,
               slot_groups: Sequence[Sequence[int]] | None = None,
               panorama: bool | None = None,
               techniques: Sequence[str] = (), scale: float = 1,
               focals: Sequence[tuple[float, float] | None] | None = None,
               morph_staging: bool = False, **options) -> tuple[tuple[Group, Rect], ...]:
        """Register one panorama, grouped sub-panoramas, or independent sources in selected windows."""
        if (group is None) == (ids is None):
            raise ValueError("Use group='name' for one group or ids=[...] for separate entrances")
        if type(morph_staging) is not bool:
            raise ValueError("morph_staging must be a boolean")
        if panorama is not None and type(panorama) is not bool:
            raise ValueError("panorama must be a boolean or None")
        if slot_groups is not None and (slots is not None or panorama is not None):
            raise ValueError("Use slot_groups alone, without slots or panorama")
        if focals is not None and options.get("focal") is not None:
            raise ValueError("Use focal or focals, not both")
        if isinstance(sources, (str, Path)):
            sources = [sources]

        if slot_groups is not None:
            if isinstance(slot_groups, (str, bytes)) or not slot_groups:
                raise ValueError("Provide a non-empty sequence of picture slot number groups")
            parsed_groups: list[list[StudySlot]] = []
            seen_slots: set[int] = set()
            for grp in slot_groups:
                if isinstance(grp, (str, bytes)) or not grp:
                    raise ValueError("Each slot group must contain at least one picture slot number")
                grp_objs: list[StudySlot] = []
                for idx in grp:
                    if type(idx) is not int or f"picture-{idx}" not in self.slots or idx in seen_slots:
                        raise ValueError("Choose distinct existing picture slot numbers across slot_groups")
                    seen_slots.add(idx)
                    grp_objs.append(self.slots[f"picture-{idx}"])
                parsed_groups.append(grp_objs)
            if len(sources) != len(parsed_groups):
                raise ValueError("Supply one source file per group in slot_groups")
            grp_focals: list[tuple[float, float] | None] = [options.pop("focal", None)] * len(parsed_groups)
            if focals is not None:
                if isinstance(focals, (str, bytes)) or len(focals) != len(parsed_groups):
                    raise ValueError("Supply one focal point or None per group in slot_groups")
                grp_focals = list(focals)
            bindings = []
            for source, grp_objs, grp_focal in zip(sources, parsed_groups, grp_focals):
                if len(grp_objs) > 1:
                    local_crop = any(slot.options.get(k) is not None for slot in grp_objs for k in ("crop", "focal"))
                    if options.get("crop") is not None or local_crop:
                        raise ValueError("Use one shared focal point per multi-slot group instead of per-window crops")
                    grp_crops = panorama_crops(
                        {slot.key: slot.box for slot in grp_objs},
                        self._slide._image(source)[1],
                        grp_focal,
                    )
                    for slot in grp_objs:
                        settings = {**options, **slot.options, "crop": grp_crops[slot.key]}
                        bindings.append((slot, source, settings))
                else:
                    slot = grp_objs[0]
                    settings = options.copy()
                    if grp_focal is not None:
                        settings["focal"] = grp_focal
                    settings.update(slot.options)
                    bindings.append((slot, source, settings))
            return self._paint_photos(bindings, group, ids, techniques, scale, morph_staging)

        if slots is None and self.foreground_slots and len(sources) == len(self.foreground_slots):
            slots = self.foreground_slots
        pictures = self.pictures
        if slots is not None:
            if (any(type(i) is not int or f"picture-{i}" not in self.slots for i in slots)
                    or len(set(slots)) != len(slots)):
                raise ValueError("Choose distinct picture slot numbers from the study")
            pictures = [self.slots[f"picture-{i}"] for i in slots]
        source_map = self._catalog[0].get("picture_sources")
        expanded_sources = False
        if panorama is not True:
            if source_map and pictures == self.pictures and len(sources) == self.photo_inputs:
                sources = [sources[i - 1] for i in source_map]
                expanded_sources = True
            elif source_map and slots is None and panorama is None:
                raise ValueError(f"Supply {self.photo_inputs} sources or select explicit slots for independent pictures")
        crops = {}
        use_panorama = self.panorama if panorama is None else panorama
        if panorama is True and len(sources) != 1:
            raise ValueError("Supply one panorama image when panorama=True")
        if panorama is None and self.panorama and slots is None and len(sources) != 1:
            raise ValueError("Supply one panorama or specify slots for independent pictures")
        if use_panorama and len(sources) == 1 and len(pictures) > 1:
            local_crop = any(slot.options.get(k) is not None for slot in pictures for k in ("crop", "focal"))
            if options.get("crop") is not None or focals is not None or local_crop:
                raise ValueError("Use one shared focal point for the panorama instead of per-window crops")
            boxes = {slot.key: slot.box for slot in pictures}
            crops = panorama_crops(boxes, self._slide._image(sources[0])[1], options.pop("focal", None))
            sources = [sources[0]] * len(pictures)
        elif not pictures or len(sources) != len(pictures):
            raise ValueError("Supply one file per main picture or use slots=[...] to select picture numbers")
        per_slot_focals: list[tuple[float, float] | None] = [None] * len(pictures)
        if focals is not None:
            if isinstance(focals, (str, bytes)):
                raise ValueError("Supply one focal point or None per selected picture")
            focal_list = list(focals)
            if len(focal_list) == len(pictures):
                per_slot_focals = focal_list
            elif expanded_sources and len(focal_list) == self.photo_inputs:
                per_slot_focals = [focal_list[i - 1] for i in source_map]
            else:
                raise ValueError("Supply one focal point or None per selected picture")
        bindings = []
        for slot, source, focal_pt in zip(pictures, sources, per_slot_focals):
            settings = options.copy()
            if focal_pt is not None:
                settings["focal"] = focal_pt
            settings.update(slot.options)
            if crops:
                settings["crop"] = crops[slot.key]
            bindings.append((slot, source, settings))
        return self._paint_photos(bindings, group, ids, techniques, scale, morph_staging)

    def _paint_photos(self, bindings, group, ids, techniques, scale, morph_staging):
        """Resolve edited windows and slot treatments before painting in original stacking order."""
        from svg_slide import Rect

        boxes = {slot.key: Rect(*slot.box) for slot, _, _ in bindings}
        clips = catalog_clips(self._catalog, self._page, boxes)
        styles = catalog_picture_styles(self._catalog, self._page, techniques=techniques or (), scale=scale)
        layers = []
        for slot, source, options in bindings:
            settings = {"clip": clips.get(slot.key), **styles.get(slot.key, {}), **options}
            layers.append((boxes[slot.key], source, settings))
        indices = {key: i for i, key in enumerate(boxes)}
        order = [indices[key] for key in self.slots if key in indices]
        targets = self._slide._study_photos(layers, order, group, ids, morph_staging=morph_staging)
        self._slide._record_study(self.handle)
        return targets


def _parse_aspects(groups: list[list[str]]) -> list[float]:
    """Keep picture order across repeated flags, comma lists and space-separated values."""
    aspects = []
    for group in groups:
        text = re.sub(r"\s*([,:/])\s*", r"\1", " ".join(group).strip())
        for item in re.split(r",|\s+", text):
            width, sep, height = item.replace("/", ":").partition(":")
            try:
                w, h = float(width), float(height) if sep else 1.0
                ratio = w / h
                if h <= 0 or not 0 < ratio < math.inf:
                    raise ValueError
            except (ValueError, ZeroDivisionError) as exc:
                raise ValueError(
                    f"Invalid --aspects value {item!r}. Use finite positive values like 1.78, 16:9 or 16/9"
                ) from exc
            aspects.append(ratio)
    return aspects


def _validate_preview_path(path: Path) -> None:
    """Validate preview output path before printing JSON or rasterizing."""
    from svg_write_guard import reject_svg_symlinks

    reject_svg_symlinks(path)
    if path.suffix.lower() not in (".svg", ".png") or path.exists():
        raise ValueError("Choose a new .svg or .png preview path")


def _preview_contours(shape):
    """Flatten the exporter's normalized curves, retaining separate subpaths and open strokes."""
    from svg_to_pptx.drawingml.paths import (
        normalize_path_commands,
        parse_svg_path,
        parse_svg_points,
        svg_path_to_absolute,
    )
    from svg_to_pptx.shape_boolean import _shape_commands

    tag = shape.tag.rsplit("}", 1)[-1]
    if tag == "polyline":
        return [parse_svg_points(shape.get("points"))]
    if tag == "path":
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(shape.get("d"))))
    else:
        commands = _shape_commands(shape)

    contours = []
    for cmd in commands:
        if cmd.cmd == "M":
            points = [tuple(cmd.args)]
            contours.append(points)
        elif cmd.cmd == "L":
            points.append(tuple(cmd.args))
        elif cmd.cmd == "Z":
            points.append(points[0])
        elif cmd.cmd == "C":
            x0, y0 = points[-1]
            x1, y1, x2, y2, x3, y3 = cmd.args
            for i in range(1, 33):
                t = i / 32
                u = 1 - t
                points.append((
                    u**3*x0 + 3*u*u*t*x1 + 3*u*t*t*x2 + t**3*x3,
                    u**3*y0 + 3*u*u*t*y1 + 3*u*t*t*y2 + t**3*y3,
                ))
    return contours


def _fill_preview_path(draw, contours, height, fill, evenodd):
    """Fill spans between winding crossings without painting over earlier layers inside holes."""
    crossings = [[] for _ in range(height)]
    for points in contours:
        # SVG closes open subpaths for the fill only. Count a shared vertex just once.
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
            low, high = sorted((math.ceil(y1 - .5), math.ceil(y2 - .5)))
            for y in range(max(0, low), min(height, high)):
                x = x1 + (y + .5 - y1) * (x2 - x1) / (y2 - y1)
                crossings[y].append((math.ceil(x - .5), 1 if y2 > y1 else -1))
    for y, row in enumerate(crossings):
        winding = left = 0
        for right, delta in sorted(row):
            if winding and right > left:
                draw.line((left, y, right - 1, y), fill=fill)
            winding += delta
            if evenodd:
                winding %= 2
            left = right


def _preview_font(size):
    from PIL import ImageFont

    from font_assets import get_cached_font_path

    for name in ("DejaVuSans.ttf", "Arial.ttf", "LiberationSans-Regular.ttf", "Inter"):
        try:
            file = get_cached_font_path(name, allow_download=False) if name == "Inter" else name
            if file:
                return ImageFont.truetype(file, size)
        except (ImportError, OSError, ValueError):
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow before 10.1
        return ImageFont.load_default()


def _pillow_preview(root) -> bytes:
    """Paint just the generated contact sheet at 2x, using the same viewports, inks and labels."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    size = int(root.get("width")), int(root.get("height"))
    background = root[0].get("fill")
    sheet = Image.new("RGB", (2 * size[0], 2 * size[1]), background)
    labels = ImageDraw.Draw(sheet)
    font = _preview_font(2 * int(root.find("text").get("font-size")))
    for node in root[1:]:
        at = 2 * int(node.get("x")), 2 * int(node.get("y"))
        if node.tag == "text":
            labels.text(at, node.text, font=font, anchor="ls", fill=node.get("fill"))
            continue
        width, height = 2 * int(node.get("width")), 2 * int(node.get("height"))
        _, _, w, h = map(float, node.get("viewBox").split())
        scale = min(width / w, height / h)
        dx, dy = (width - w * scale) / 2, (height - h * scale) / 2
        card = Image.new("RGB", (width, height), background)
        draw = ImageDraw.Draw(card)
        for shape in node:
            contours = [[(dx + x * scale, dy + y * scale) for x, y in points]
                        for points in _preview_contours(shape)]
            if len(contours) == 1 and shape.tag != "path":
                draw.polygon(contours[0], fill=shape.get("fill"))
            else:
                rule = shape.get("fill-rule", shape.get("clip-rule"))
                _fill_preview_path(draw, contours, height, shape.get("fill"), rule == "evenodd")
            if stroke := shape.get("stroke"):
                pen = max(1, round(float(shape.get("stroke-width")) * scale))
                for points in contours:
                    draw.line(points, fill=stroke, width=pen)
        sheet.paste(card, at)
    buffer = BytesIO()
    lanczos = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    sheet.resize(size, lanczos).save(buffer, format="PNG")
    return buffer.getvalue()


def _preview(path, rows, frame):
    """Sketch only study geometry. Never read pictures, slide copy or private banks."""
    from tempfile import TemporaryDirectory
    from xml.etree import ElementTree as ET

    from svg_slide import Rect, _contour

    _validate_preview_path(path)
    if not rows:
        print("No matching studies. Preview skipped. Use the job guidance or broaden the query.", file=sys.stderr)
        return
    columns = min(3, len(rows))
    width, height = 480 * columns, 310 * math.ceil(len(rows) / columns)
    root = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(width), height=str(height))
    ET.SubElement(root, "rect", width="100%", height="100%", fill="#F4F2EC")
    for index, row in enumerate(rows):
        x, y = 10 + index % columns * 480, 10 + index // columns * 310
        w, h = _picture_frame(row, frame)
        area = ET.SubElement(root, "svg", x=str(x), y=str(y), width="460", height="260", viewBox=f"0 0 {w} {h}")
        ET.SubElement(area, "rect", width=str(w), height=str(h), fill="white")
        boxes = catalog_regions([row], row["page"], (0, 0, w, h))
        clips = catalog_clips([row], row["page"], boxes)
        main = {f"picture-{i}" for i, *_ in _principal_pictures(row)}
        for key, box in sorted(boxes.items(), key=lambda pair: pair[0].startswith("text-")):
            if "picture_slots" in row and key.startswith("picture-") and key not in main:
                continue
            if key.startswith("text-"):
                left, top, a, b = box
                bar = min(h * .035, b * .45)
                shape = ET.SubElement(area, "rect", x=str(left), y=str(top+(b-bar)/2), width=str(a), height=str(bar))
                shape.set("fill", "#C3552A" if b >= h * .075 else "#1D302C")
            else:
                shape = _contour(Rect(*box), "window", clips.get(key), None, 0)
                ink = "#8192AC"
                if key.startswith("picture-"):
                    ink = "#17726D" if key in main and box[2]*box[3] < .98*w*h else "#C9DBD5"
                shape.set("fill", ink)
                shape.set("stroke", "white")
                shape.set("stroke-width", str(w / 920))
                area.append(shape)
        label = ET.SubElement(root, "text", x=str(x), y=str(y+282), fill="#17342F",
                              **{"font-family": "sans-serif", "font-size": "13"})
        ref = _study_label(row)
        base = row.get("family") or row.get("method") or row["job"]
        contour = _silhouette_contour(row)
        suffix = f"{base} · {contour[0]}" if contour else base
        if row.get("_sampled"):
            suffix = f"[sample] {suffix}"
        label.text = f"{index+1:02d}  /  {ref}  /  {suffix}"
    payload = ET.tostring(root, encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    notice = None
    if path.suffix.lower() == ".png":
        from svg_draft import _render_png

        with TemporaryDirectory() as temp:
            out = Path(temp) / "preview.png"
            try:
                _render_png(payload, out, (width, height), 2 if len(rows) == 1 else 1, None)
            except RuntimeError as exc:
                if "Install rsvg-convert or cairosvg" not in str(exc):
                    raise RuntimeError(f"PNG preview rendering failed: {exc}") from exc
                try:
                    payload = _pillow_preview(root)
                except Exception as fallback:
                    path = path.with_suffix(".svg")
                    _validate_preview_path(path)
                    notice = f"Pillow preview unavailable ({type(fallback).__name__}). Wrote SVG preview to {path}"
                else:
                    notice = "Used Pillow wireframe fallback. Install rsvg-convert or cairosvg for higher fidelity."
            else:
                payload = out.read_bytes()
    with path.open("xb") as stream:
        stream.write(payload)
    if notice:
        print(notice, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    from pptx_ooxml.layout_techniques import TREATMENTS

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    parser.add_argument("--project", type=Path, help=argparse.SUPPRESS)  # Accepted by older authoring scripts.
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--job", choices=tuple(RECIPES), action="append")
    mode.add_argument("--motion", choices=_MOTION_KINDS,
                      help="Find motion studies, required assets and original picture slots before authoring")
    mode.add_argument("--page", type=str,
                      help="Scale one catalog study to --frame (page number with --catalog, or a handle like studio:101 / C031)")
    mode.add_argument("--list", action="store_true", help="List studies by catalog and page without their geometry")
    mode.add_argument("--methods", action="store_true", help="Browse one example per composition method")
    filters = parser.add_mutually_exclusive_group()
    filters.add_argument("--family", choices=_FAMILIES, help="Narrow a job or list to one composition family")
    filters.add_argument("--method", help="Filter a job or list one example per group in this method")
    filters.add_argument("--group", type=str.upper, help="List all variants of a study group, e.g. C034")
    parser.add_argument("--preview", type=Path, help="Sketch a page or matching job references in a new .svg or .png")
    parser.add_argument("--items", type=int, help="Semantic units, independent of image count")
    parser.add_argument("--images", type=int, help="Available photos, including zero")
    parser.add_argument("--aspects", action="append", nargs="+", metavar="RATIO",
                        help="Positive picture ratios in reading order (1.78, 16:9 or 16/9). "
                             "Separate with spaces or commas, or repeat --aspects")
    parser.add_argument("--reorder", action="store_true",
                        help="Allow independent pictures to change places to reduce cropping")
    parser.add_argument("--technique", choices=sorted({*TREATMENTS.values(), "alpha-gradient"}),
                        help="Restrict reference matches to one observed treatment")
    parser.add_argument("--reserve", type=float, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="Prefer studies clear of pictures and charts here. Use frame fractions X Y W H or X,Y,W,H")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--catalog", type=str, help="Use only the supplied content-free catalog")
    sources.add_argument("--no-local", action="store_true",
                         help="Propose new regions without built-in or local studies")
    parser.add_argument("--frame", type=float, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="Output coordinates, e.g. 64 80 1152 520 in slide units or 0 0 1 1 for fractions")
    parser.add_argument("--gap", type=float,
                        help="Job layout gutter in frame units (default 16, or 0 inside the unit square)")
    parser.add_argument("--sample", nargs="?", const=_DEFAULT_SAMPLE, type=int, metavar="N",
                        help=f"Sample N diverse sculpted silhouettes across distinct contour buckets (default {DEFAULT_SAMPLE_COUNT}, 3x3 preview)")
    parser.add_argument("--role", choices=_PAGE_ROLES, action="append",
                        help="Filter studies by natural slide role (cover, toc, section, content, ending); repeatable")
    parser.add_argument("--tone", choices=_SILHOUETTE_TONES,
                        help="Filter silhouettes by visual register (restrained or expressive)")
    parser.add_argument("--exclude", action="append", nargs="+", metavar="HANDLE",
                        help="Exclude already-used study handles (e.g. studio:67, studio:258, C034) from results")
    parser.add_argument("--seed", type=int,
                        help="Optional RNG seed for reproducible --sample selection")
    parser.add_argument("--all", action="store_true",
                        help="Include non-featured long-tail text/grid studies in --job recommendations")
    args = parser.parse_args(expand_rect_args(argv, "--reserve"))
    try:
        if args.motion:
            if args.sample is not None or args.method or args.group:
                raise ValueError("Use --motion separately from --sample, --method and --group")
            args.list = True
        if not (args.job or args.page is not None or args.list or args.methods):
            if args.sample is not None:
                args.list = True
            else:
                raise ValueError("Choose a mode: --job, --motion, --page, --list, --methods, or --sample")
        roles = _normalize_roles(args.role)
        excluded = _parse_excludes(args.exclude)
        if args.all and (not args.job or args.no_local):
            raise ValueError("Use --all with --job to include non-featured long-tail studies")
        if args.seed is not None and args.sample is None:
            raise ValueError("Use --seed with --sample")
        if args.tone is not None and (args.page is not None or args.methods or args.no_local or args.method or args.group):
            raise ValueError("Use --tone with --job, --sample, or --list (without --method/--group/--no-local)")
        if roles and (args.page is not None or args.methods or args.no_local or args.group or (args.list and args.method)):
            raise ValueError("Use --role with --job, --sample, or --list (without --method/--group)")
        if args.sample is not None:
            if args.sample is not _DEFAULT_SAMPLE and args.sample < 1:
                raise ValueError("Choose a positive integer for --sample")
            if args.page is not None or args.methods or args.no_local or args.group or args.method:
                raise ValueError("Use --sample with --job or --list without --method (optionally with --role, --tone, --family, --images, --aspects, --reserve, --exclude)")
        if excluded and not (args.job or args.list):
            raise ValueError("Use --exclude with --job or --list")
        if args.preview and (args.methods or args.no_local):
            raise ValueError("Use --preview with --page, --job, or a filtered/sampled --list")
        if args.preview and args.list and not (args.family or args.method or args.group or roles
                                               or args.motion or args.tone or args.sample is not None):
            raise ValueError("Filter --list with --family, --method, --group, --role, --tone or --sample before rendering --preview")
        if args.group and not args.list:
            raise ValueError("Use --group with --list")
        if (args.family or args.method) and (args.no_local or args.page is not None or args.methods):
            raise ValueError("Use --family or --method with --list or a --job that searches studies")
        if args.list or args.methods:
            if args.list and args.sample is not None:
                if args.no_local or args.items is not None or args.gap is not None:
                    raise ValueError("Use --job with --items/--gap, or study filters with --sample")
                if args.reorder and not args.aspects:
                    raise ValueError("Use --reorder with --aspects for unordered pictures")
                if args.aspects:
                    args.aspects = _parse_aspects(args.aspects)
                    if args.images not in (None, len(args.aspects)):
                        raise ValueError("Supply one --aspects value per picture (--images)")
                    args.images = len(args.aspects)
            else:
                disallowed = [args.items, args.aspects, args.frame, args.gap, args.reserve, args.technique]
                if args.methods or args.method or args.group:
                    disallowed.append(args.images)
                if args.no_local or args.reorder or any(v is not None for v in disallowed):
                    raise ValueError("Use study filters when browsing, or --job/--sample for material queries")
                if args.images is not None and args.images < 0:
                    raise ValueError("Use a nonnegative photo count for --images")
            catalog = load_study(args.catalog, cli=True) if args.catalog else _load_discovered_catalogs()
            if args.methods or args.method:
                filtered_catalog = [r for r in catalog if not excluded or _row_exclude_key(r) not in excluded]
                entries = browse_methods(filtered_catalog, args.method)
                preview_source = filtered_catalog
            elif args.sample is not None:
                sample_count = DEFAULT_SAMPLE_COUNT if args.sample is _DEFAULT_SAMPLE else args.sample
                sampled_items = sample_studio_studies(
                    catalog, sample_count, images=args.images, family=args.family, role=roles or None,
                    tone=args.tone, aspects=args.aspects, frame=args.frame, reorder=args.reorder,
                    reserve=args.reserve, technique=args.technique, exclude=excluded, seed=args.seed,
                )
                entries = []
                for r, plan, adapt in sampled_items:
                    entry = dict(
                        catalog=r["catalog"], page=r["page"], job=r["job"], items=r["items"],
                        picture_windows=_picture_windows(r), layout=_layout_summary(r, args.frame),
                        **_study_info(r),
                    )
                    framing = _row_framing(r, args.frame, args.aspects)
                    if framing:
                        entry["framing"] = framing
                    if plan:
                        entry["binding"] = plan
                    if adapt:
                        entry["adapt"] = adapt
                    entries.append(entry)
                preview_source = [r for r, _, _ in sampled_items]
            else:
                if args.group:
                    catalog = sorted((r for r in catalog if r.get("study_group") == args.group),
                                     key=lambda r: r["_method_order"])

                def _matches_list_images(row: dict) -> bool:
                    if args.images is None:
                        return True
                    pw = _picture_windows(row) or 0
                    pi = _photo_inputs(row, pw)
                    if args.images == 0:
                        return pi == 0
                    return pi == args.images or (_is_flexible_study(row) and 1 <= args.images <= pw)

                matched_rows = [
                    r for r in catalog
                    if (not args.family or r.get("family") == args.family)
                    and (not args.motion or r.get("motion", {}).get("kind") == args.motion)
                    and (not roles or _matches_role(r, roles))
                    and (not args.tone or _study_tone(r) == args.tone)
                    and _matches_list_images(r)
                    and (not excluded or _row_exclude_key(r) not in excluded)
                ]
                if roles:
                    # Place curated role-tagged silhouettes ahead of uncurated content fallbacks.
                    matched_rows.sort(key=lambda r: (0 if _study_roles(r) is not None else 1))
                describe = _motion_info if args.motion else _study_info
                entries = [dict(catalog=r["catalog"], page=r["page"], job=r["job"], items=r["items"],
                                picture_windows=_picture_windows(r), **describe(r))
                           for r in matched_rows]
                preview_source = matched_rows
            if args.preview:
                _validate_preview_path(args.preview)
            print(json.dumps(entries, ensure_ascii=False, separators=(",", ":")))
            if args.preview:
                if args.sample is not None:
                    preview_rows = [dict(r, _sampled=True) for r in preview_source]
                else:
                    lookup = {(r["catalog"], r["page"]): r for r in preview_source}
                    all_rows = [lookup[e["catalog"], e["page"]] for e in entries]
                    if len(all_rows) > 18:
                        print(
                            f"Preview limited to first 18 of {len(all_rows)} studies; "
                            f"use --sample {DEFAULT_SAMPLE_COUNT} or narrow filters.",
                            file=sys.stderr,
                        )
                    preview_rows = all_rows[:18]
                _preview(args.preview, preview_rows, args.frame)
            return 0
        if args.reorder and not args.aspects:
            raise ValueError("Use --reorder with --aspects for unordered pictures")
        if args.aspects:
            args.aspects = _parse_aspects(args.aspects)
            if args.images not in (None, len(args.aspects)):
                raise ValueError("Supply one --aspects value per picture (--images)")
            args.images = len(args.aspects)
        if args.page is not None:
            raw_page = args.page.strip()
            catalog_arg = args.catalog
            if _STUDY_SHORTHAND_RE.fullmatch(raw_page):
                if catalog_arg:
                    raise ValueError("Pass either a study handle like studio:101 or --catalog with a page number, not both")
                catalog_arg, page_num = _resolve_study_ref(raw_page, None)
            else:
                try:
                    page_num = int(raw_page)
                except ValueError as exc:
                    raise ValueError(
                        "Provide a positive page number with --catalog, or a study handle like studio:101 / C031"
                    ) from exc
            if not catalog_arg or not args.frame:
                raise ValueError("Provide --catalog and --frame with --page (or a handle like studio:101 with --frame)")
            catalog = load_study(catalog_arg, cli=True)
            boxes = catalog_regions(catalog, page_num, args.frame)
            row = _for_inputs(_study(catalog, page_num), args.images)
            framing = _row_framing(row, args.frame, args.aspects)
            result = {"page": page_num, "job": row["job"], "items": row["items"], **_study_info(row),
                      **({"framing": framing} if framing else {}),
                      "picture_slots": [slot[0] for slot in _picture_order(row)],
                      "boxes": boxes, "clips": catalog_clips(catalog, page_num, boxes),
                      "picture_options": catalog_picture_styles(catalog, page_num), "design": row.get("design", {})}
            if args.aspects:
                result["binding"] = catalog_picture_fit(row, args.aspects, frame=args.frame, reorder=args.reorder)
                if result["binding"] and row.get("panorama"):
                    # Unit-square output coordinates still represent the native canvas aspect.
                    physical = catalog_regions([row], page_num, (0, 0, *_picture_frame(row, args.frame)))
                    selected = {f"picture-{i}": physical[f"picture-{i}"] for i in result["picture_slots"]}
                    result["binding"]["crops"] = panorama_crops(selected, (args.aspects[0], 1))
            if args.preview:
                _validate_preview_path(args.preview)
            print(json.dumps(result))
            if args.preview:
                _preview(args.preview, [row], args.frame)
            return 0
        if args.items is None:
            raise ValueError("Provide --items with --job")
        options = [recommend(job, args.items, args.images) for job in args.job]
        catalog = []
        if args.catalog:
            catalog = load_study(args.catalog, cli=True)
        elif not args.no_local:
            catalog = _load_discovered_catalogs()
        if catalog or args.catalog:
            # Resolve formal references across all --job options first so --sample never collides
            # with a formal recommendation from another job in the same call.
            for option in options:
                option["references"] = reference_candidates(
                    catalog, option["job"], args.items, args.images, reserve=args.reserve,
                    technique=args.technique, aspects=args.aspects, frame=args.frame, reorder=args.reorder,
                    family=args.family, method=args.method, role=roles or None, tone=args.tone,
                    exclude=excluded, featured_only=not args.all,
                )
            all_ref_keys = {
                key
                for opt in options
                for r in opt["references"]
                if (key := _row_exclude_key(r))
            }
            if args.sample is not None:
                sample_count = (
                    max(1, DEFAULT_SAMPLE_COUNT - len(all_ref_keys))
                    if args.sample is _DEFAULT_SAMPLE
                    else args.sample
                )
                sampled_items = sample_studio_studies(
                    catalog, sample_count, images=args.images, family=args.family, role=roles or None,
                    tone=args.tone, aspects=args.aspects, frame=args.frame, reorder=args.reorder,
                    reserve=args.reserve, technique=args.technique,
                    exclude=excluded | all_ref_keys, seed=args.seed,
                )
                sampled_entries = []
                for r, plan, adapt in sampled_items:
                    entry = dict(
                        catalog=r.get("catalog"), page=r["page"], job=r["job"], items=r["items"],
                        images=r["images"], picture_windows=_picture_windows(r), charts=r["charts"],
                        layout=_layout_summary(r, args.frame), **_study_info(r),
                    )
                    framing = _row_framing(r, args.frame, args.aspects)
                    if framing:
                        entry["framing"] = framing
                    if plan:
                        entry["binding"] = plan
                    if adapt:
                        entry["adapt"] = adapt
                    sampled_entries.append(entry)
                for option in options:
                    option["sampled"] = [dict(e) for e in sampled_entries]
            for option in options:
                if args.aspects and option["references"]:
                    binding = ("Use slots=ref['binding']['slots'] for reordered pictures."
                               if args.reorder else "Slots follow input order.")
                    if any(r.get("panorama") for r in option["references"]):
                        binding += " For panorama, one source spans every listed slot."
                    if any(r.get("picture_sources") for r in option["references"]):
                        binding += " Repeated source numbers link independently cropped views. Supply each file once."
                    option["binding_note"] = (f"{binding} box_retained is a source area fraction before clipping. "
                                              "Inspect subjects and edges after fitting.")
            for option in options:
                if any(row["picture_windows"] for row in (*option["references"], *option.get("sampled", ()))):
                    option["reuse"] = ("study = s.study(ref['handle'], frame=box) or s.study(catalog, page=N, frame=box). "
                                       "study.photos(files, group='views') or ids=names (optional panorama=True/False or slot_groups=[[...], ...]). "
                                       "Check framing, asset_needs and caution before sourcing; optional techniques= apply to linked slots only.")
                    break
        else:
            _validate_reserve(args.reserve)
        if args.frame:
            for option in options:
                option["boxes"] = composition_regions(option["job"], args.items, args.frame, gap=args.gap)
        if args.preview:
            _validate_preview_path(args.preview)
        print(json.dumps(options, ensure_ascii=False, separators=(",", ":")))
        if args.preview:
            lookup = {(r["catalog"], r["page"]): r for r in catalog}
            rows = []
            seen_preview: set[tuple[str | None, int]] = set()
            # Render all formal references first so they always keep their primary identity before [sample] tiles.
            for key, is_sampled in (("references", False), ("sampled", True)):
                for opt in options:
                    for r in opt.get(key, ()):
                        ident = (r["catalog"], r["page"])
                        if ident in seen_preview:
                            continue
                        seen_preview.add(ident)
                        base_row = _for_inputs(lookup[ident], args.images)
                        rows.append(dict(base_row, _sampled=True) if is_sampled else base_row)
            _preview(args.preview, rows, args.frame)
        return 0
    except _CATALOG_ERRORS as exc:
        print(f"Composition recall failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
