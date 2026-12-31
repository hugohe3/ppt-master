#!/usr/bin/env python3
"""
PPT Master - Objective Framing Telemetry

Measure panels, enclosed text, shared rules, edge-bleed photos, headline
positions and non-rectangular visuals for the informational [CARRIERS] receipt.
Produces observations only (no warnings, errors, or subjective quotas).

Usage:
    Import from svg_quality.checker during carrier receipt recording.

Examples:
    from svg_quality.frame_density import analyze_page_framing, summarize_deck_framing

Dependencies:
    Standard library and local SVG XML / affine transform support.
"""

from __future__ import annotations

from collections import deque
import re
from xml.etree import ElementTree as ET

from svg_to_pptx.drawingml.elements import parse_project_nested_svg_crop
from svg_to_pptx.drawingml.paths import (
    _clip_curve_bounds,
    normalize_path_commands,
    parse_svg_path,
    svg_path_to_absolute,
)
from svg_to_pptx.drawingml.utils import (
    IDENTITY_MATRIX,
    accumulated_transform_matrix,
    parse_inline_style,
    parse_svg_color,
    resolve_project_radii,
    transform_point,
)
from svg_to_pptx.native_objects.marker_common import _element_local_bbox
from svg_to_pptx.semantic_markers import is_static_page_frame
from svg_xml import BOOLEAN_ATTR

from .xml_support import local_name

_IGNORED_SUBTREE_TAGS = frozenset({
    "clippath",
    "defs",
    "marker",
    "mask",
    "metadata",
    "pattern",
    "style",
    "symbol",
})

_NON_RECT_SHAPES = frozenset({"circle", "ellipse", "polygon", "path"})
_RECT_LIKE_PRESETS = frozenset({
    "rect",
    "roundRect",
    "snip1Rect",
    "snip2SameRect",
    "snip2DiagRect",
    "snipRoundRect",
    "round1Rect",
    "round2SameRect",
    "round2DiagRect",
    "plaque",
})

_CLIP_URL_RE = re.compile(r"url\(\s*['\"]?#([^)'\"]+)['\"]?\s*\)", re.IGNORECASE)


def _parse_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    text = raw.strip()
    if text.endswith("px"):
        text = text[:-2].strip()
    try:
        return float(text)
    except ValueError:
        return None


def _inline_style(element: ET.Element) -> dict[str, str]:
    return parse_inline_style(element.get("style"))


def _zero_opacity(value: str | None) -> bool:
    if not value:
        return False
    opacity = _parse_float(value.strip().removesuffix("%"))
    return opacity is not None and opacity <= 0


def _effective_attr(
    element: ET.Element,
    name: str,
    parent_by_id: dict[int, ET.Element],
    root: ET.Element,
) -> str | None:
    cur: ET.Element | None = element
    while cur is not None:
        styles = _inline_style(cur)
        if name in styles:
            return styles[name]
        val = cur.get(name)
        if val is not None:
            return val
        if cur is root:
            break
        cur = parent_by_id.get(id(cur))
    return None


def _is_hidden_or_non_visual(
    element: ET.Element,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
    canvas: tuple[float, float, float, float] | None = None,
) -> bool:
    cur: ET.Element | None = element
    while cur is not None:
        if cur is not root and local_name(cur).casefold() in _IGNORED_SUBTREE_TAGS:
            return True
        styles = _inline_style(cur)
        if (styles.get("display") or cur.get("display") or "").strip().lower() == "none":
            return True
        if (styles.get("visibility") or cur.get("visibility") or "").strip().lower() in {"hidden", "collapse"}:
            return True
        if _zero_opacity(styles.get("opacity") or cur.get("opacity")):
            return True
        if canvas and cur.get("data-pptx-morph-staging") == "true" and local_name(cur) == "g":
            # Module bounds are already in slide coordinates, even for translated groups.
            bounds = _parse_bounds_attr(cur.get("data-pptx-bounds"))
            if bounds and _intersect_boxes(bounds, canvas) is None:
                return True
        if cur is root:
            break
        cur = parent_by_id.get(id(cur))
    return False


def _has_ancestor_attr(
    element: ET.Element,
    attr: str,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    cur: ET.Element | None = element
    while cur is not None and cur is not root:
        if cur.get(attr) is not None:
            return True
        cur = parent_by_id.get(id(cur))
    return False


def _in_native_object_subtree(
    element: ET.Element,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    return (
        _has_ancestor_attr(element, "data-pptx-replace-with", root, parent_by_id)
        or _has_ancestor_attr(element, "data-pptx-native", root, parent_by_id)
    )


def _has_link_or_trigger_ancestor(
    element: ET.Element,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
    trigger_ids: set[str],
) -> bool:
    cur: ET.Element | None = element
    while cur is not None and cur is not root:
        if local_name(cur).casefold() == "a":
            return True
        if cur.get("href") or cur.get("{http://www.w3.org/1999/xlink}href"):
            if local_name(cur).casefold() != "image":
                return True
        cid = (cur.get("id") or "").strip()
        if cid and cid in trigger_ids:
            return True
        cur = parent_by_id.get(id(cur))
    return False


def _is_visible_paint(raw: str | None) -> bool:
    if raw is None:
        return False
    val = raw.strip().lower()
    return bool(val) and val != "none" and parse_svg_color(val)[1] > 0


def _has_visible_stroke(
    element: ET.Element,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    stroke = _effective_attr(element, "stroke", parent_by_id, root)
    if not _is_visible_paint(stroke):
        return False
    sw = _parse_float(_effective_attr(element, "stroke-width", parent_by_id, root))
    if sw is not None and sw <= 0:
        return False
    return not _zero_opacity(_effective_attr(element, "stroke-opacity", parent_by_id, root))


def _has_visible_fill(
    element: ET.Element,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    fill = _effective_attr(element, "fill", parent_by_id, root)
    # The default black fill still respects inherited fill-opacity.
    if fill is not None and not _is_visible_paint(fill):
        return False
    return not _zero_opacity(_effective_attr(element, "fill-opacity", parent_by_id, root))


def _has_visible_text(
    element: ET.Element,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    """Count a text anchor only when a run actually paints glyphs."""
    for run in element.iter():
        if local_name(run) not in {"text", "tspan", "a"}:
            continue
        # A child's tail is painted with its parent's style.
        if not (run.text or "").strip() and not any((child.tail or "").strip() for child in run):
            continue
        if run is not element and _is_hidden_or_non_visual(run, root, parent_by_id):
            continue
        if _has_visible_fill(run, root, parent_by_id) or _has_visible_stroke(run, root, parent_by_id):
            return True
    return False


def _parse_bounds_attr(raw: str | None) -> tuple[float, float, float, float] | None:
    if not raw:
        return None
    parts = re.split(r"[\s,]+", raw.strip())
    if len(parts) != 4:
        return None
    vals = [_parse_float(p) for p in parts]
    if any(v is None for v in vals):
        return None
    x, y, w, h = vals  # type: ignore[misc]
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def _safe_matrix(element: ET.Element, parent_by_id: dict[int, ET.Element]):
    try:
        return accumulated_transform_matrix(element, parent_by_id)
    except (ValueError, TypeError):
        return IDENTITY_MATRIX


def _transform_box(
    box: tuple[float, float, float, float],
    matrix,
) -> tuple[float, float, float, float]:
    if matrix == IDENTITY_MATRIX:
        return box
    x, y, w, h = box
    pts = [
        transform_point(matrix, x, y),
        transform_point(matrix, x + w, y),
        transform_point(matrix, x, y + h),
        transform_point(matrix, x + w, y + h),
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def _intersect_boxes(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> tuple[float, float, float, float] | None:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1 = max(ax, bx)
    y1 = max(ay, by)
    x2 = min(ax + aw, bx + bw)
    y2 = min(ay + ah, by + bh)
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2 - x1, y2 - y1


def _local_box(elem: ET.Element) -> tuple[float, float, float, float] | None:
    """Reuse the exporter's shape bounds. Geometry validation owns malformed inputs."""
    try:
        if local_name(elem) == "path":
            # Use actual curve extrema even when the optional Skia engine is absent.
            commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(elem.get("d", ""))))
            bounds = _clip_curve_bounds(commands) if commands else None
        else:
            bounds = _element_local_bbox(elem)
    except (ValueError, RuntimeError, ArithmeticError):
        return None
    if bounds is None:
        return None
    x, y, right, bottom = bounds
    return x, y, right - x, bottom - y


def _clip_map(root: ET.Element, parent_by_id: dict[int, ET.Element]) -> dict:
    """Index clip bounds and contour types independently of their use order."""
    clips = {}
    for elem in root.iter():
        if local_name(elem).casefold() != "clippath":
            continue
        cid = (elem.get("id") or "").strip()
        if not cid:
            continue
        shapes = [
            c for c in elem if (local_name(c) in _NON_RECT_SHAPES or local_name(c) == "rect")
            and not _is_hidden_or_non_visual(c, elem, parent_by_id)
        ]
        if len(shapes) != 1:
            continue
        shape = shapes[0]
        box = _local_box(shape)
        if not box or min(box[2:]) <= 0:
            continue
        try:
            shaped = local_name(shape) != "rect" or min(resolve_project_radii(shape)) > 0
        except ValueError:
            continue
        relative = elem.get("clipPathUnits") == "objectBoundingBox"
        clips[cid] = _transform_box(box, _safe_matrix(shape, parent_by_id)), shaped, relative
    return clips


def _clip_for(elem: ET.Element, clips: dict):
    raw = _inline_style(elem).get("clip-path") or elem.get("clip-path") or ""
    match = _CLIP_URL_RE.search(raw)
    return clips.get(match.group(1).strip()) if match else None


def _effective_box(
    elem: ET.Element,
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
    clips: dict,
) -> tuple[tuple[float, float, float, float] | None, bool]:
    """Measure the slide-space box and any non-rectangular clip actually applied."""
    local = _local_box(elem)
    if local is None:
        return None, False
    shaped = False
    cur: ET.Element | None = elem
    parent = parent_by_id.get(id(elem))
    if (
        local_name(elem) == "image" and parent is not None
        and parent is not root and local_name(parent) == "svg"
    ):
        try:
            crop = parse_project_nested_svg_crop(parent, parent_by_id)
        except (ValueError, ArithmeticError):
            return None, False  # The crop validator owns malformed wrappers.
        # Clip the unit image in source space, then project into the outer viewport.
        window = (crop.view_box_x, crop.view_box_y, crop.view_box_width, crop.view_box_height)
        source = _intersect_boxes(local, window)
        if source and (clip := _clip_for(elem, clips)):
            clip_box, shaped, _ = clip
            source = _intersect_boxes(source, clip_box)
        if source is None:
            return None, False
        x, y, w, h = source
        sx, sy = crop.width / crop.view_box_width, crop.height / crop.view_box_height
        visible = (
            crop.x + (x - crop.view_box_x) * sx, crop.y + (y - crop.view_box_y) * sy,
            w * sx, h * sy,
        )
        local = (crop.x, crop.y, crop.width, crop.height)
        cur = parent
    else:
        visible = local
    box = _transform_box(visible, _safe_matrix(cur, parent_by_id))
    while cur is not None and cur is not root and box is not None:
        if clip := _clip_for(cur, clips):
            clip_box, non_rect, relative = clip
            if relative:
                x, y, w, h = local
                cx, cy, cw, ch = clip_box
                clip_box = x + cx * w, y + cy * h, cw * w, ch * h
            shaped |= non_rect
            clip_page = _transform_box(clip_box, _safe_matrix(cur, parent_by_id))
            box = _intersect_boxes(box, clip_page)
        cur = parent_by_id.get(id(cur))
    return box, shaped


def _is_frame_or_preset(elem: ET.Element, parent_by_id: dict[int, ET.Element]) -> bool:
    """Exclude page chrome and fallback paths that merely preview native presets."""
    cur: ET.Element | None = elem
    while cur is not None:
        if cur.get("data-pptx-prst") or is_static_page_frame(
            cur.get("data-pptx-role"), cur.get("data-pptx-placeholder"),
        ):
            return True
        cur = parent_by_id.get(id(cur))
    return False


def _connector_target_ids(elements: list[ET.Element]) -> set[str]:
    targets: set[str] = set()
    for elem in elements:
        for attr in (
            "data-pptx-start-shape-id",
            "data-pptx-end-shape-id",
            "data-pptx-start-target",
            "data-pptx-end-target",
        ):
            raw = (elem.get(attr) or "").strip()
            if raw:
                # Only legacy targets append a numeric connection site to the ID.
                if attr.endswith("-target"):
                    target, _, site = raw.rpartition(":")
                    if target and site.isascii() and site.isdecimal():
                        raw = target.strip()
                targets.add(raw)
    return targets


def _point_in_box(px: float, py: float, box: tuple[float, float, float, float]) -> bool:
    x, y, w, h = box
    return x <= px <= x + w and y <= py <= y + h


def _strictly_inside(
    inner: tuple[float, float, float, float],
    outer: tuple[float, float, float, float],
) -> bool:
    ix, iy, iw, ih = inner
    ox, oy, ow, oh = outer
    if iw * ih >= ow * oh:
        return False
    return ox - 1.0 <= ix and oy - 1.0 <= iy and ix + iw <= ox + ow + 1.0 and iy + ih <= oy + oh + 1.0


def _repeated_size_clusters(boxes: list[tuple[float, float, float, float]]) -> int:
    """Count order-independent size clusters with >= 3 similarly sized panels (12% tolerance)."""
    n = len(boxes)
    if n < 3:
        return 0
    dims = [(b[2], b[3]) for b in boxes]
    visited = [False] * n
    clusters = 0
    for start in range(n):
        if visited[start]:
            continue
        queue: deque[int] = deque([start])
        visited[start] = True
        size = 0
        while queue:
            cur = queue.popleft()
            size += 1
            wc, hc = dims[cur]
            for nxt in range(n):
                if visited[nxt]:
                    continue
                wn, hn = dims[nxt]
                if (
                    abs(wc - wn) <= 0.12 * max(wc, wn)
                    and abs(hc - hn) <= 0.12 * max(hc, hn)
                ):
                    visited[nxt] = True
                    queue.append(nxt)
        if size >= 3:
            clusters += 1
    return clusters


def analyze_page_framing(
    root: ET.Element,
    parent_by_id: dict[int, ET.Element],
    canvas: tuple[float, float, float, float],
    *,
    trigger_ids: set[str] | None = None,
) -> dict:
    """Return objective per-page framing telemetry (informational, never blocking)."""
    if canvas[2] <= 0 or canvas[3] <= 0:
        canvas = 0.0, 0.0, 1280.0, 720.0
    vx, vy, vw, vh = canvas
    canvas_area = vw * vh
    min_dim = min(vw, vh)
    elements = [
        elem for elem in root.iter()
        if elem is not root and not _is_hidden_or_non_visual(elem, root, parent_by_id, canvas)
        and not _in_native_object_subtree(elem, root, parent_by_id)
    ]
    target_ids = _connector_target_ids(elements)
    active_triggers = set(trigger_ids or ())
    clips = _clip_map(root, parent_by_id)

    # 1. Collect ordinary prose text anchors outside native replacement subtrees.
    text_anchors: list[tuple[float, float]] = []
    headlines: list[tuple[float, float, float]] = []
    for elem in elements:
        if local_name(elem) != "text" or not _has_visible_text(elem, root, parent_by_id):
            continue
        tx = _parse_float(elem.get("x", "0"))
        ty = _parse_float(elem.get("y", "0"))
        if tx is None or ty is None:
            continue
        px, py = transform_point(_safe_matrix(elem, parent_by_id), tx, ty)
        text_anchors.append((px, py))
        font_size = _parse_float(_effective_attr(elem, "font-size", parent_by_id, root))
        if (
            font_size is not None and font_size >= 24
            and vx <= px <= vx + vw and vy <= py <= vy + 0.25 * vh
        ):
            headlines.append((-font_size, py, px))

    # 2. Collect visible mid-size rectangular panels outside native objects.
    content_boxes: list[tuple[float, float, float, float]] = []
    stroked_boxes: list[tuple[float, float, float, float]] = []
    functional_frames = 0
    seen_preset_rects: set[int] = set()

    for elem in elements:
        tag = local_name(elem)
        box: tuple[float, float, float, float] | None = None
        is_stroked = False
        is_filled = False
        elem_id = (elem.get("id") or "").strip()

        prst = (elem.get("data-pptx-prst") or "").strip()
        if prst in _RECT_LIKE_PRESETS:
            raw_box = _parse_bounds_attr(elem.get("data-pptx-frame") or elem.get("data-pptx-bounds"))
            if raw_box is not None:
                box = _transform_box(raw_box, _safe_matrix(elem, parent_by_id))
                # Inspect the preset's own geometry children for stroke/fill.
                for child in elem.iter():
                    ctag = local_name(child)
                    if ctag in {"path", "rect", "polygon"}:
                        if _has_visible_stroke(child, root, parent_by_id):
                            is_stroked = True
                        if _has_visible_fill(child, root, parent_by_id):
                            is_filled = True
                        if ctag == "rect":
                            seen_preset_rects.add(id(child))
        elif tag == "rect" and id(elem) not in seen_preset_rects:
            if _has_ancestor_attr(elem, "data-pptx-prst", root, parent_by_id):
                continue
            rx = _parse_float(elem.get("x")) or 0.0
            ry = _parse_float(elem.get("y")) or 0.0
            rw = _parse_float(elem.get("width")) or 0.0
            rh = _parse_float(elem.get("height")) or 0.0
            if rw > 0 and rh > 0:
                box = _transform_box((rx, ry, rw, rh), _safe_matrix(elem, parent_by_id))
                is_stroked = _has_visible_stroke(elem, root, parent_by_id)
                is_filled = _has_visible_fill(elem, root, parent_by_id)
        else:
            continue

        if box is None or not (is_stroked or is_filled):
            continue
        bx, by, bw, bh = box
        area_share = (bw * bh) / canvas_area
        if bw >= 0.90 * vw and bh >= 0.90 * vh:
            continue
        if bw < 0.08 * vw or bh < 0.06 * vh or area_share < 0.01 or area_share > 0.45:
            continue

        is_functional = (
            (elem_id and elem_id in target_ids)
            or _has_link_or_trigger_ancestor(elem, root, parent_by_id, active_triggers)
        )
        if is_functional:
            functional_frames += 1
            continue

        encloses_text = any(_point_in_box(tx, ty, box) for tx, ty in text_anchors)
        if encloses_text:
            content_boxes.append(box)
            if is_stroked:
                stroked_boxes.append(box)
        elif is_stroked:
            # Stroked mid-size empty/diagram frame outside native objects.
            stroked_boxes.append(box)

    # 3. Enclosed ordinary text count (against prose-enclosing or stroked containers).
    enclosing_boxes = list(content_boxes)
    for sb in stroked_boxes:
        if sb not in enclosing_boxes:
            enclosing_boxes.append(sb)
    enclosed_text = sum(
        1 for tx, ty in text_anchors
        if any(_point_in_box(tx, ty, b) for b in enclosing_boxes)
    )
    enclosed_pct = round(100.0 * enclosed_text / len(text_anchors), 1) if text_anchors else 0.0

    # 4. Nested content panels and repeated panel clusters.
    nested_panels = sum(
        1 for i, inner in enumerate(content_boxes)
        if any(i != j and _strictly_inside(inner, outer) for j, outer in enumerate(content_boxes))
    )
    repeated_groups = _repeated_size_clusters(content_boxes)

    # 5. Open shared hairline rules (visible horizontal/vertical lines outside native objects & cards).
    shared_rules = 0
    for elem in elements:
        if local_name(elem) != "line":
            continue
        if not _has_visible_stroke(elem, root, parent_by_id):
            continue
        x1 = _parse_float(elem.get("x1"))
        y1 = _parse_float(elem.get("y1"))
        x2 = _parse_float(elem.get("x2"))
        y2 = _parse_float(elem.get("y2"))
        if None in (x1, y1, x2, y2):
            continue
        mat = _safe_matrix(elem, parent_by_id)
        px1, py1 = transform_point(mat, x1, y1)  # type: ignore[arg-type]
        px2, py2 = transform_point(mat, x2, y2)  # type: ignore[arg-type]
        dx = abs(px2 - px1)
        dy = abs(py2 - py1)
        is_axis_aligned = (dx <= 1.0 and dy >= 0.08 * min_dim) or (dy <= 1.0 and dx >= 0.08 * min_dim)
        if not is_axis_aligned:
            continue
        mx = (px1 + px2) / 2.0
        my = (py1 + py2) / 2.0
        if any(_point_in_box(mx, my, b) for b in content_boxes):
            continue
        shared_rules += 1

    # 6. Edge-bleed photos, visible apertures, Boolean compositions and freeform geometry.
    edge_bleed_photos = 0
    non_rect_visual = False
    for elem in elements:
        tag = local_name(elem)
        boolean = BOOLEAN_ATTR in elem.attrib or BOOLEAN_ATTR + "-expanded" in elem.attrib
        if tag != "image" and non_rect_visual:
            continue
        if tag not in _NON_RECT_SHAPES and tag != "image" and not boolean and not (clips and tag == "rect"):
            continue
        if boolean:
            non_rect_visual = True
            continue
        if tag != "image" and not (
            _has_visible_fill(elem, root, parent_by_id) or _has_visible_stroke(elem, root, parent_by_id)
        ):
            continue
        box, shaped = _effective_box(elem, root, parent_by_id, clips)
        if box is None:
            continue
        ix, iy, iw, ih = box
        if ix + iw <= vx or iy + ih <= vy or ix >= vx + vw or iy >= vy + vh:
            continue
        if shaped:
            non_rect_visual = True
        if tag != "image":
            if (
                tag in _NON_RECT_SHAPES and max(iw, ih) >= 0.08 * min_dim
                and not _is_frame_or_preset(elem, parent_by_id)
                and (min(iw, ih) > 0 or _has_visible_stroke(elem, root, parent_by_id))
            ):
                non_rect_visual = True
            continue
        if _effective_attr(elem, "data-pptx-role", parent_by_id, root) == "background":
            continue
        touches_edge = (
            ix <= vx + 2.0
            or iy <= vy + 2.0
            or ix + iw >= vx + vw - 2.0
            or iy + ih >= vy + vh - 2.0
        )
        if touches_edge:
            edge_bleed_photos += 1

    return {
        "page_role": (root.get("data-pptx-page-role") or "").strip().lower(),
        "top_header_y": min(headlines)[1] if headlines else None,
        "non_rect_visual": non_rect_visual or edge_bleed_photos > 0,
        "content_panels": len(content_boxes),
        "stroked_panels": len(stroked_boxes),
        "repeated_panel_groups": repeated_groups,
        "nested_panels": nested_panels,
        "ordinary_text_count": len(text_anchors),
        "enclosed_text_count": enclosed_text,
        "enclosed_text_pct": enclosed_pct,
        "shared_rules": shared_rules,
        "edge_bleed_photos": edge_bleed_photos,
        "functional_frames": functional_frames,
    }


def _shared_top_header_pages(content: list[dict]) -> int:
    """Find the largest set within 14 px of one common (possibly unobserved) center."""
    ys = sorted(page["top_header_y"] for page in content if page.get("top_header_y") is not None)
    left = best = 0
    for right, y in enumerate(ys):
        while y - ys[left] > 2 * 14:
            left += 1
        best = max(best, right - left + 1)
    return best if best >= 2 else 0


def summarize_deck_framing(page_entries: list[tuple[str, dict]]) -> dict:
    """Aggregate per-page framing observations across a partial or full deck."""
    pages = len(page_entries)
    if pages == 0:
        return {}
    content = [
        entry for _, entry in page_entries if entry.get("page_role") not in {"cover", "ending", "closing", "section"}
    ]
    content_panels = sum(int(entry.get("content_panels", 0)) for _, entry in page_entries)
    stroked_panels = sum(int(entry.get("stroked_panels", 0)) for _, entry in page_entries)
    repeated_groups = sum(int(entry.get("repeated_panel_groups", 0)) for _, entry in page_entries)
    nested_panels = sum(int(entry.get("nested_panels", 0)) for _, entry in page_entries)
    ordinary_text = sum(int(entry.get("ordinary_text_count", 0)) for _, entry in page_entries)
    enclosed_text = sum(int(entry.get("enclosed_text_count", 0)) for _, entry in page_entries)
    shared_rules = sum(int(entry.get("shared_rules", 0)) for _, entry in page_entries)
    edge_bleed_photos = sum(int(entry.get("edge_bleed_photos", 0)) for _, entry in page_entries)
    functional_frames = sum(int(entry.get("functional_frames", 0)) for _, entry in page_entries)
    repeated_pages = [
        name for name, entry in page_entries if int(entry.get("repeated_panel_groups", 0)) > 0
    ]
    return {
        "pages": pages,
        "content_pages": len(content),
        "shared_top_header_pages": _shared_top_header_pages(content),
        "non_rect_visual_pages": sum(bool(entry.get("non_rect_visual")) for _, entry in page_entries),
        "content_panels": content_panels,
        "content_per_slide": round(content_panels / pages, 2),
        "stroked_panels": stroked_panels,
        "stroked_per_slide": round(stroked_panels / pages, 2),
        "repeated_panel_groups": repeated_groups,
        "repeated_panel_pages": repeated_pages,
        "nested_panels": nested_panels,
        "ordinary_text_count": ordinary_text,
        "enclosed_text_count": enclosed_text,
        "enclosed_text_pct": round(100.0 * enclosed_text / ordinary_text, 1) if ordinary_text else 0.0,
        "shared_rules": shared_rules,
        "edge_bleed_photos": edge_bleed_photos,
        "functional_frames": functional_frames,
    }
