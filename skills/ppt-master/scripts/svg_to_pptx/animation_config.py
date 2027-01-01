"""Motion sidecar loading, SVG target scanning, and validation."""

from __future__ import annotations

import json
import math
import re
import statistics
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any
from xml.etree import ElementTree as ET

from delivery_artifacts import write_atomic_json
from hyperlink_contract import SHAPE_HYPERLINK_ATTR, anchor_wrapped_group, effective_top_level

from pptx_animations import (
    ANIMATIONS,
    ANIMATION_AFTER_EFFECTS,
    ANIMATION_MODES,
    ANIMATION_RESTARTS,
    ANIMATION_TIMING_OPTION_FIELDS,
    ANIMATION_TRIGGERS,
    animation_effect_supports_bounce_end,
    animation_seconds_to_milliseconds,
    normalize_animation_effect,
    normalize_animation_effect_options,
    normalize_animation_effect_request,
    normalize_animation_trigger,
)
from pptx_sounds import validate_sound_payload
from pptx_transitions import (
    MAX_OOXML_MILLISECONDS,
    normalize_transition_effect,
    normalize_transition_effect_request,
    validate_seconds,
)
from slide_roster import discover_slide_svgs
from svg_xml import read_svg_root

from .drawingml.utils import SVG_NS
from .pptx_package.narration import AUDIO_CONTENT_TYPES
from .semantic_markers import is_static_page_frame


_NON_VISUAL_TAGS = frozenset(('defs', 'title', 'desc', 'metadata', 'style'))
_INHERITANCE_SENSITIVE_ANIMATION_FIELDS = frozenset({
    'effect',
    'effect_options',
    'repeat_count',
    'repeat_duration',
    'accelerate',
    'decelerate',
    'bounce_end',
})
_GROUP_EFFECT_FIELDS = frozenset({
    'effect',
    'effect_options',
    'duration',
    'delay',
    'order',
    'trigger',
    'trigger_shape',
    *ANIMATION_TIMING_OPTION_FIELDS,
    'after_effect',
    'sound',
})
_CHROME_ID_TOKENS = frozenset({
    'background', 'bg',
    'decoration', 'decorations', 'decor',
    'header', 'footer',
    'chrome', 'watermark',
    'pagenumber', 'pagenum', 'slidenumber', 'slidenum',
    'logo', 'nav',
})
# `rule` is chrome only as a bare id or a decorative line name (`rule`,
# `rule-2`, `hairline-rule`); a content group such as `commit-rule` is not.
_RULE_TOKENS = frozenset({'rule', 'rules'})
_RULE_QUALIFIERS = frozenset({
    'hairline', 'thin', 'horizontal', 'vertical', 'h', 'v',
    'top', 'bottom', 'left', 'right', 'mid', 'middle',
    'section', 'page', 'title', 'header', 'footer', 'divider',
})


@dataclass(frozen=True)
class GroupTarget:
    """Top-level SVG group available for PowerPoint animation anchoring."""

    slide: str
    group_id: str
    order: int
    chrome: bool = False
    structurally_static: bool = False
    has_hyperlink: bool = False
    hidden_reason: str | None = None
    placeholder: str | None = None
    on_structured_page: bool = False
    morph_staging: bool = False


@dataclass(frozen=True)
class MorphPair:
    """One explicit PowerPoint Morph identity across adjacent slides."""

    source_slide: str
    destination_slide: str
    key: str
    source_group_id: str
    destination_group_id: str

    @property
    def shape_name(self) -> str:
        """Return the Selection Pane name PowerPoint uses for forced matching."""
        return f'!!{self.key}'


@dataclass(frozen=True)
class MorphCandidate:
    """One advisory cross-slide Morph pairing candidate discovered from SVG geometry."""

    source_slide: str
    destination_slide: str
    source_group_id: str
    destination_group_id: str
    reason: str
    detail: str
    source_bounds: tuple[float, float, float, float] | None = None
    destination_bounds: tuple[float, float, float, float] | None = None


def _tag_name(elem: ET.Element) -> str:
    return elem.tag.replace(f'{{{SVG_NS}}}', '')


def is_chrome_id(elem_id: str | None) -> bool:
    """Return whether a group id represents static slide chrome."""
    if not elem_id:
        return False
    lower = elem_id.lower()
    compact = lower.replace('-', '').replace('_', '')
    if compact in _CHROME_ID_TOKENS:
        return True
    tokens = [t for t in re.split(r'[-_]', lower) if t]
    if any(t in _CHROME_ID_TOKENS for t in tokens):
        return True
    if compact in _RULE_TOKENS:
        return True
    if tokens and tokens[0] in _RULE_TOKENS and all(
        t.isdigit() or t in _RULE_QUALIFIERS for t in tokens[1:]
    ):
        return True
    if tokens and tokens[-1] in _RULE_TOKENS and all(
        t in _RULE_QUALIFIERS or t.isdigit() for t in tokens[:-1]
    ):
        return True
    return False


_TITLE_BLOCK_TOKENS = frozenset({'header', 'footer'})
_FONT_SIZE_RE = re.compile(r'font-size\s*:\s*([0-9.]+)')


def _font_size_px(elem: ET.Element) -> float | None:
    """Return an element's own font-size in px from its attribute or style."""
    raw = elem.get('font-size')
    if raw is None:
        match = _FONT_SIZE_RE.search(elem.get('style') or '')
        raw = match.group(1) if match else None
    if raw is None:
        return None
    try:
        return float(re.match(r'[0-9.]+', raw.strip()).group(0))
    except (AttributeError, ValueError):
        return None


def _text_sizes(scope: ET.Element) -> list[float]:
    """Return every declared font-size among text runs under ``scope``."""
    return [
        size
        for elem in scope.iter()
        if _tag_name(elem) in {'text', 'tspan'}
        for size in (_font_size_px(elem),)
        if size is not None
    ]


def _max_text_size(scope: ET.Element) -> float | None:
    sizes = _text_sizes(scope)
    return max(sizes) if sizes else None


def _page_reference_size(root: ET.Element) -> float | None:
    """Return the median of the page's distinct text sizes.

    Running labels and page numbers sit below it; a title block sits at or
    above it even when a hero numeral is the page's largest text.
    """
    distinct = sorted(set(_text_sizes(root)))
    return statistics.median(distinct) if distinct else None


def _holds_page_title(group: ET.Element, reference_size: float | None) -> bool:
    """A header/footer-named group whose text reaches the page's median size
    is the title block, not chrome."""
    if reference_size is None:
        return False
    group_max = _max_text_size(group)
    return group_max is not None and group_max >= reference_size - 1e-6


def _names_title_block(group_id: str) -> bool:
    tokens = re.split(r'[-_]', group_id.lower())
    return any(t in _TITLE_BLOCK_TOKENS for t in tokens if t)


def scan_root_primitives(svg_path: Path) -> dict[str, str]:
    """Return id -> description for visible direct-root non-group elements."""
    root = read_svg_root(svg_path)
    primitives: dict[str, str] = {}
    for raw_child in root:
        child = effective_top_level(raw_child)
        wrapped_by_anchor = child is not raw_child
        tag = _tag_name(child)
        if tag in _NON_VISUAL_TAGS or tag == 'g':
            continue
        elem_id = usable_animation_group_id(child.get('id'))
        if elem_id is None:
            continue
        role = child.get('data-pptx-role')
        description = f'<{tag}>'
        if role:
            description += f' with data-pptx-role="{role}"'
        primitives[elem_id] = description
    return primitives


def usable_animation_group_id(raw: str | None) -> str | None:
    """Return one nonblank SVG animation anchor verbatim, else ``None``."""
    return raw if raw and raw.strip() else None


def scan_svg_targets(
    svg_path: Path,
    *,
    include_hidden: bool = False,
    for_playback: bool = False,
) -> tuple[list[GroupTarget], list[str]]:
    """Scan one SVG for top-level visible group ids and anonymous groups."""
    # The converter imports animation policy; defer this shared visibility scan.
    from .drawingml.converter import collect_hidden_visuals

    root = read_svg_root(svg_path)
    hidden_by_id = {id(element): reason for element, reason in collect_hidden_visuals(root)}
    targets: list[GroupTarget] = []
    anonymous_groups: list[str] = []
    visual_index = 0
    page_reference_size = _page_reference_size(root)

    for raw_child in root:
        child = effective_top_level(raw_child)
        wrapped_by_anchor = child is not raw_child
        tag = _tag_name(child)
        if tag in _NON_VISUAL_TAGS:
            continue
        visual_index += 1
        if tag != 'g':
            continue
        hidden_reason = hidden_by_id.get(id(child))
        if hidden_reason and not include_hidden:
            continue
        group_id = usable_animation_group_id(child.get('id'))
        if group_id is None:
            if hidden_reason is None:
                anonymous_groups.append(f'{svg_path.stem}: top-level group #{visual_index}')
            continue
        role = child.get('data-pptx-role')
        placeholder = child.get('data-pptx-placeholder')
        has_explicit_semantics = role is not None or placeholder is not None
        has_structural_layer = child.get('data-pptx-layer') is not None
        semantic_static = (
            has_explicit_semantics
            and is_static_page_frame(role, placeholder)
        )
        # A static role/placeholder marker makes a group chrome (kept out of
        # scaffold, listing, and automatic animation) but not structural: an
        # explicit sidecar entry may still animate or Morph-pair it. Only a
        # ``data-pptx-layer`` group is structural.
        structurally_static = has_structural_layer
        if has_structural_layer:
            chrome = True
        elif has_explicit_semantics:
            chrome = semantic_static
        else:
            chrome = is_chrome_id(group_id)
            # The scaffold can suggest an explicit title build. Playback
            # excludes a chrome id until a sidecar names it.
            if (
                not for_playback and chrome
                and _names_title_block(group_id)
                and _holds_page_title(child, page_reference_size)
            ):
                chrome = False
        targets.append(
            GroupTarget(
                slide=svg_path.stem,
                group_id=group_id,
                order=visual_index,
                chrome=chrome,
                structurally_static=structurally_static,
                hidden_reason=hidden_reason,
                placeholder=placeholder,
                on_structured_page=root.get('data-pptx-layout') is not None,
                morph_staging=child.get('data-pptx-morph-staging') == 'true',
                has_hyperlink=(
                    wrapped_by_anchor
                    or raw_child.get(SHAPE_HYPERLINK_ATTR) is not None
                    or any(
                        _tag_name(descendant) == 'a'
                        or descendant.get(SHAPE_HYPERLINK_ATTR) is not None
                        for descendant in child.iter()
                    )
                ),
            )
        )

    return targets, anonymous_groups


def _duplicate_target_ids(targets: list[GroupTarget]) -> tuple[str, ...]:
    """Return duplicate top-level animation anchors in deterministic order."""
    counts: dict[str, int] = {}
    for target in targets:
        counts[target.group_id] = counts.get(target.group_id, 0) + 1
    return tuple(sorted(group_id for group_id, count in counts.items() if count > 1))


def _duplicate_target_error(slide_name: str, duplicates: tuple[str, ...]) -> str:
    rendered = ', '.join(repr(group_id) for group_id in duplicates)
    return (
        f'SVG slide "{slide_name}" has duplicate top-level group id(s): '
        f'{rendered}; animation target ids must be unique'
    )


def _require_unique_target_ids(
    slide_name: str,
    targets: list[GroupTarget],
) -> None:
    duplicates = _duplicate_target_ids(targets)
    if duplicates:
        raise ValueError(_duplicate_target_error(slide_name, duplicates))


ROUNDTRIP_AUTHORING_DIR = 'authoring-svg-flat'
ROUNDTRIP_PAGE_PLAN = 'page_plan.json'


def resolve_slide_svg_files(project_path: Path) -> tuple[list[Path], str | None]:
    """Return the project's slide SVGs in output order, or an error message.

    A Generate project keeps its roster in ``svg_output/``. A round-trip
    workspace keeps it in ``authoring-svg-flat/``; when ``page_plan.json``
    exists its ``pages`` order is the output roster (each entry's ``svg``
    name, else the source page's ``slide_NN.svg``), which is the roster the
    round-trip exporter reads the sidecar against. A plan the exporter would
    reject falls back to the authoring files in filename order.
    """
    svg_dir = project_path / 'svg_output'
    if svg_dir.is_dir():
        return discover_slide_svgs(svg_dir), None
    authoring_dir = project_path / ROUNDTRIP_AUTHORING_DIR
    if not authoring_dir.is_dir():
        return [], f'svg_output directory not found: {svg_dir}'
    files = discover_slide_svgs(authoring_dir)
    plan_path = project_path / ROUNDTRIP_PAGE_PLAN
    if not plan_path.is_file():
        return files, None
    by_source: dict[int, Path] = {}
    for path in files:
        match = re.fullmatch(r'slide_(\d+)', path.stem)
        if match:
            by_source[int(match.group(1))] = path
    try:
        pages = json.loads(plan_path.read_text(encoding='utf-8')).get('pages')
    except (OSError, ValueError, AttributeError):
        return files, None
    if not isinstance(pages, list):
        return files, None
    ordered: list[Path] = []
    for raw in pages:
        if not isinstance(raw, dict):
            return files, None
        svg_name = raw.get('svg')
        if isinstance(svg_name, str) and svg_name:
            path = authoring_dir / svg_name
        else:
            path = by_source.get(raw.get('source_slide'))
        if path is None or not path.is_file():
            return files, None
        ordered.append(path)
    return (ordered or files), None


def scan_project_targets(
    project_path: Path,
    *,
    svg_files: list[Path] | None = None,
    include_hidden: bool = False,
) -> tuple[dict[str, list[GroupTarget]], list[str]]:
    """Scan selected SVG files, defaulting to the project's slide roster."""
    targets_by_slide: dict[str, list[GroupTarget]] = {}
    anonymous_groups: list[str] = []
    if svg_files is None:
        svg_files, error = resolve_slide_svg_files(project_path)
        if error is not None:
            return targets_by_slide, [error]

    for svg_path in svg_files:
        targets, anonymous = scan_svg_targets(svg_path, include_hidden=include_hidden)
        targets_by_slide[svg_path.stem] = targets
        anonymous_groups.extend(anonymous)

    return targets_by_slide, anonymous_groups


def advance_only_config(config: dict) -> dict:
    """Keep inherited and per-slide dwell times when visual motion is off."""
    def mapping(value: object) -> dict:
        return value if isinstance(value, dict) else {}

    def advance(scope: object) -> dict:
        transition = mapping(mapping(scope).get('transition'))
        if 'auto_advance' in transition:
            return {'transition': {'auto_advance': transition['auto_advance']}}
        return {}

    return {
        'defaults': advance(config.get('defaults')),
        'slides': {
            name: timing for name, slide in mapping(config.get('slides')).items()
            if (timing := advance(slide))
        },
    }


def resolve_animation_config_source(
    project_path: Path,
    requested_config: str | None,
    *,
    recorded_narration: bool,
    no_animations: bool,
    roundtrip: bool,
) -> str | None:
    """Resolve the animation sidecar selected for this export."""
    if requested_config is not None or not recorded_narration or no_animations:
        return requested_config

    if roundtrip:
        return (
            'animations.json'
            if (project_path / 'animations.json').is_file()
            else None
        )

    canonical_exists = (project_path / 'animations.json').is_file()
    narration_exists = (project_path / 'narration_animations.json').is_file()
    if canonical_exists or narration_exists:
        return 'narration_animations.json'
    return None


def default_config_path(project_path: Path) -> Path:
    return project_path / 'animations.json'


def unique_motion_fields(fields: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON keys before a sparse edit could discard a value."""
    result = {}
    for name, value in fields:
        if name in result:
            raise ValueError(f'Duplicate JSON key {name!r}')
        result[name] = value
    return result


def load_animation_config(
    project_path: Path, config_path: str | None = None, *, reject_duplicates: bool = False,
) -> dict[str, Any] | None:
    """Load animation config; only an absent default sidecar is optional."""
    if config_path is not None:
        if not config_path.strip():
            raise ValueError('Animation config path must be non-empty')
        path = Path(config_path)
    else:
        path = default_config_path(project_path)
    if config_path is not None and not path.is_absolute():
        path = project_path / path
    if not path.exists():
        if config_path is not None:
            raise FileNotFoundError(f'Animation config does not exist: {path}')
        return None

    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f, object_pairs_hook=unique_motion_fields if reject_duplicates else None)
    if not isinstance(data, dict):
        raise ValueError(f'Animation config must be a JSON object: {path}')
    if data.get('version', 1) != 1:
        raise ValueError(f'Unsupported animation config version: {data.get("version")}')
    return data


def _valid_transition_effect(effect: str) -> bool:
    try:
        normalize_transition_effect(effect)
    except ValueError:
        return False
    return True


def _animation_effect_error(
    value: dict[str, Any], label: str, *, require_effect: bool = False,
) -> str | None:
    """Validate each effect and its options at the authored scope, before inheritance."""
    options = value.get('effect_options')
    if 'effect' not in value:
        if require_effect:
            return f'animations.json {label}.effect is required'
        if options is not None:
            return f'animations.json {label} effect_options requires an explicit effect'
        return None
    if not isinstance(value['effect'], str):
        return f'animations.json {label}: animation effect must be a string'
    try:
        normalize_animation_effect_request(value['effect'], options)
    except ValueError as exc:
        return f'animations.json {label}: {exc}'
    return None


def resolve_slide_animation_config(
    default_animation: dict[str, Any],
    slide_animation: dict[str, Any],
) -> dict[str, Any]:
    """Merge one slide animation over defaults using writer inheritance rules."""
    resolved = dict(default_animation)
    if 'effect' in slide_animation and 'effect_options' not in slide_animation:
        resolved.pop('effect_options', None)
    resolved.update(slide_animation)
    return resolved


def animation_group_effect_entries(
    group_cfg: dict[str, Any],
    *,
    path: str,
) -> tuple[tuple[str, dict[str, Any]], ...]:
    """Expand one legacy group block or one ordered multi-effect envelope."""
    if 'effects' not in group_cfg:
        return ((path, group_cfg),)

    extra_fields = sorted(set(group_cfg) - {'effects'})
    if extra_fields:
        rendered = ', '.join(repr(field) for field in extra_fields)
        raise ValueError(
            f'animations.json {path} cannot combine "effects" with '
            f'other group-level field(s): {rendered}'
        )
    effects = group_cfg['effects']
    if not isinstance(effects, list):
        raise ValueError(f'animations.json {path}.effects must be an array')
    if not effects:
        raise ValueError(
            f'animations.json {path}.effects must contain at least one effect'
        )

    entries: list[tuple[str, dict[str, Any]]] = []
    for index, effect_cfg in enumerate(effects):
        effect_path = f'{path}.effects[{index}]'
        if not isinstance(effect_cfg, dict):
            raise ValueError(
                f'animations.json {effect_path} must be an object'
            )
        if 'effect' not in effect_cfg:
            raise ValueError(
                f'animations.json {effect_path}.effect is required'
            )
        entries.append((effect_path, effect_cfg))
    return tuple(entries)


@dataclass(frozen=True)
class AnimationEffectRow:
    """One active sidecar row and its source address in export order."""

    group_id: str
    source_index: int
    index: int | None
    path: str
    config: dict[str, Any]
    effect: str


def ordered_animation_effects(
    group_ids: list[str],
    slide_name: str,
    groups: dict[str, Any],
    slide_effect: str | None,
) -> list[AnimationEffectRow]:
    """Order rows by explicit or inherited order, then SVG and effect order."""
    ordered: list[tuple[int, AnimationEffectRow]] = []
    inherited_order = 0
    for source_index, group_id in enumerate(group_ids):
        group = groups.get(group_id, {})
        if not isinstance(group, dict):
            raise ValueError(f'animations.json group "{group_id}" must be an object')
        path = (
            f'slides[{json.dumps(slide_name, ensure_ascii=False)}]'
            f'.groups[{json.dumps(group_id, ensure_ascii=False)}]'
        )
        entries = animation_group_effect_entries(group, path=path)
        # The nearest numbered group sets the order, even when it decreases.
        # For a lifecycle the last explicit row wins.
        for effect_path, cfg in entries:
            if 'order' in cfg:
                order = cfg['order']
                if isinstance(order, bool) or not isinstance(order, int) or order <= 0:
                    raise ValueError(f'animations.json {effect_path}.order must be a positive integer')
                inherited_order = order
        for index, (effect_path, cfg) in enumerate(entries):
            effect = normalize_animation_effect(cfg.get('effect', slide_effect))
            if effect is not None:
                ordered.append((cfg.get('order', inherited_order), AnimationEffectRow(
                    group_id, source_index, index if 'effects' in group else None, effect_path, cfg, effect,
                )))
    return [row for _, row in sorted(ordered, key=lambda item: item[0])]


def _animation_parameter_errors(
    value: dict[str, Any],
    label: str,
    *,
    sound_is_path: bool = True,
) -> list[str]:
    """Validate timing and playback parameters shared by all scopes."""
    errors: list[str] = []

    repeat_count = value.get('repeat_count')
    repeat_duration = value.get('repeat_duration')
    if repeat_count is not None:
        if (
            isinstance(repeat_count, bool)
            or not isinstance(repeat_count, (int, float))
            or not math.isfinite(float(repeat_count))
            or float(repeat_count) <= 0
            or float(repeat_count) * 1000 > 4_294_967_295
        ):
            errors.append(
                f'animations.json {label} repeat_count must be a positive number: '
                f'{repeat_count!r}'
            )
    if repeat_duration is not None:
        try:
            animation_seconds_to_milliseconds(
                repeat_duration,
                f'animations.json {label} repeat_duration',
                allow_zero=False,
            )
        except ValueError as exc:
            errors.append(str(exc))
    if repeat_count is not None and repeat_duration is not None:
        errors.append(
            f'animations.json {label} repeat_count and repeat_duration '
            'are mutually exclusive'
        )

    for field in ('auto_reverse', 'rewind'):
        if field in value and not isinstance(value[field], bool):
            errors.append(
                f'animations.json {label} {field} must be a boolean: '
                f'{value[field]!r}'
            )
    ratios: dict[str, float] = {}
    for field in ('accelerate', 'decelerate', 'bounce_end'):
        if field not in value:
            continue
        raw_ratio = value[field]
        if (
            isinstance(raw_ratio, bool)
            or not isinstance(raw_ratio, (int, float))
            or not math.isfinite(float(raw_ratio))
            or not 0 <= float(raw_ratio) <= 1
        ):
            errors.append(
                f'animations.json {label} {field} must be between 0 and 1: '
                f'{raw_ratio!r}'
            )
        else:
            ratios[field] = float(raw_ratio)
    if ratios.get('accelerate', 0) + ratios.get('decelerate', 0) > 1:
        errors.append(
            f'animations.json {label} accelerate + decelerate must not exceed 1'
        )
    if ratios.get('bounce_end', 0) and ratios.get('decelerate', 0):
        errors.append(
            f'animations.json {label} bounce_end and decelerate are '
            'mutually exclusive in PowerPoint'
        )

    if 'restart' in value and value['restart'] not in ANIMATION_RESTARTS:
        errors.append(
            f'animations.json {label} restart must be one of '
            f'{", ".join(ANIMATION_RESTARTS)}: {value["restart"]!r}'
        )

    if 'after_effect' in value:
        after_effect = value['after_effect']
        if isinstance(after_effect, str):
            after_type = after_effect
            after_color = None
        elif isinstance(after_effect, dict):
            unknown = set(after_effect) - {'type', 'color'}
            for field in sorted(unknown):
                errors.append(
                    f'animations.json {label} after_effect has unknown field: {field}'
                )
            after_type = after_effect.get('type', 'none')
            after_color = after_effect.get('color')
        else:
            after_type = None
            after_color = None
            errors.append(
                f'animations.json {label} after_effect must be a string or object'
            )
        if after_type is not None and after_type not in ANIMATION_AFTER_EFFECTS:
            errors.append(
                f'animations.json {label} after_effect.type must be one of '
                f'{", ".join(ANIMATION_AFTER_EFFECTS)}: {after_type!r}'
            )
        elif after_type == 'dim':
            if after_color is None:
                errors.append(
                    f'animations.json {label} dim after_effect requires color'
                )
            else:
                try:
                    normalize_animation_effect_options(
                        'emphasis_change_fill_color',
                        {'color': after_color},
                    )
                except ValueError as exc:
                    errors.append(f'animations.json {label}: {exc}')
        elif after_color is not None:
            errors.append(
                f'animations.json {label} after_effect.color is valid only '
                'with type "dim"'
            )

    if 'sound' in value:
        sound = value['sound']
        if sound_is_path and (
            not isinstance(sound, str) or not sound.strip()
        ):
            errors.append(
                f'animations.json {label} sound must be a non-empty path string'
            )
        elif sound_is_path and Path(sound).suffix.lower() not in AUDIO_CONTENT_TYPES:
            errors.append(
                f'animations.json {label} sound must use .m4a, .mp3, or .wav'
            )
    return errors


def _animation_trigger_error(trigger: object, label: str) -> str | None:
    if not isinstance(trigger, str):
        return f'animations.json {label} animation trigger must be a string'
    try:
        normalize_animation_trigger(trigger)
    except ValueError:
        valid = ', '.join(ANIMATION_TRIGGERS)
        return (
            f'animations.json {label} has unknown animation trigger: {trigger}; '
            f'valid triggers: {valid}'
        )
    return None


def _unknown_field_errors(
    value: dict[str, Any],
    allowed: frozenset[str],
    label: str,
) -> list[str]:
    return [
        f'animations.json {label} has unknown field: {field}'
        for field in sorted(set(value) - allowed)
    ]


def validate_transition_config(config: dict[str, Any]) -> list[str]:
    """Return fatal transition-sidecar errors that must block export."""
    errors: list[str] = []
    defaults = config.get('defaults', {})
    default_effect = 'fade'
    if not isinstance(defaults, dict):
        errors.append('animations.json field "defaults" must be an object')
    else:
        errors.extend(
            _transition_scope_errors(
                defaults,
                'defaults',
                inherited_effect='fade',
            )
        )
        transition_defaults = defaults.get('transition', {})
        if isinstance(transition_defaults, dict):
            value = transition_defaults.get('effect', default_effect)
            if isinstance(value, str) and _valid_transition_effect(value):
                default_effect = value

    slides = config.get('slides', {})
    if not isinstance(slides, dict):
        errors.append('animations.json field "slides" must be an object')
        return errors
    for slide_name, slide_cfg in slides.items():
        if not isinstance(slide_cfg, dict):
            errors.append(f'animations.json slide "{slide_name}" must be an object')
            continue
        errors.extend(
            _transition_scope_errors(
                slide_cfg,
                f'slide "{slide_name}"',
                inherited_effect=default_effect,
            )
        )
        errors.extend(_morph_scope_errors(slide_name, slide_cfg))
    return errors


def _transition_scope_errors(
    scope: dict[str, Any],
    label: str,
    *,
    inherited_effect: str,
) -> list[str]:
    if 'transition' not in scope:
        return []
    transition = scope['transition']
    if not isinstance(transition, dict):
        return [f'animations.json {label} field "transition" must be an object']

    errors = _unknown_field_errors(
        transition,
        frozenset({
            'effect',
            'effect_options',
            'duration',
            'auto_advance',
            'sound',
        }),
        f'{label} transition',
    )
    effect = transition.get('effect', inherited_effect)
    effect_options = transition.get('effect_options')
    if effect_options is not None and 'effect' not in transition:
        errors.append(
            f'animations.json {label} transition effect_options requires '
            'an explicit effect'
        )
    else:
        try:
            normalize_transition_effect_request(effect, effect_options)
        except ValueError as exc:
            errors.append(f'animations.json {label} transition: {exc}')
    try:
        duration_allows_zero = (
            normalize_transition_effect(effect) is None
        )
    except ValueError:
        duration_allows_zero = False
    for field, allow_zero in (
        ('duration', duration_allows_zero),
        ('auto_advance', True),
    ):
        if field not in transition:
            continue
        try:
            validate_seconds(
                transition[field],
                f'animations.json {label} transition {field}',
                allow_zero=allow_zero,
            )
        except ValueError as exc:
            errors.append(str(exc))
    if 'sound' in transition:
        sound = transition['sound']
        if sound is None:
            return errors
        if not isinstance(sound, str) or not sound.strip():
            errors.append(
                f'animations.json {label} transition sound must be a '
                'non-empty project-relative .wav path or null'
            )
        elif Path(sound).is_absolute() or PureWindowsPath(sound).drive:
            errors.append(
                f'animations.json {label} transition sound must be '
                f'project-relative: {sound!r}'
            )
        elif Path(sound).suffix.lower() != '.wav':
            errors.append(
                f'animations.json {label} transition sound must use .wav'
            )
    return errors


def _morph_scope_errors(
    slide_name: object,
    slide_cfg: dict[str, Any],
) -> list[str]:
    """Validate one destination slide's deterministic Morph declaration."""
    if 'morph' not in slide_cfg:
        return []
    label = f'slide "{slide_name}" morph'
    morph = slide_cfg['morph']
    if not isinstance(morph, dict):
        return [f'animations.json {label} must be an object']

    errors = _unknown_field_errors(
        morph,
        frozenset({'from', 'pairs'}),
        label,
    )
    source_slide = morph.get('from')
    if not isinstance(source_slide, str) or not source_slide.strip():
        errors.append(
            f'animations.json {label} field "from" must be a non-empty slide stem'
        )

    pairs = morph.get('pairs')
    if not isinstance(pairs, dict) or not pairs:
        errors.append(
            f'animations.json {label} field "pairs" must be a non-empty object'
        )
    else:
        source_groups: dict[str, str] = {}
        destination_groups: dict[str, str] = {}
        for key, pair in pairs.items():
            pair_label = f'{label} pair "{key}"'
            if (
                not isinstance(key, str)
                or not key.strip()
                or key != key.strip()
                or key.startswith('!!')
                or any(ord(char) < 32 for char in key)
            ):
                errors.append(
                    f'animations.json {pair_label} key must be a trimmed, '
                    'non-empty name without the !! prefix or control characters'
                )
            if not isinstance(pair, dict):
                errors.append(f'animations.json {pair_label} must be an object')
                continue
            errors.extend(
                _unknown_field_errors(
                    pair,
                    frozenset({'from', 'to'}),
                    pair_label,
                )
            )
            for field in ('from', 'to'):
                value = pair.get(field)
                if not isinstance(value, str) or not value.strip():
                    errors.append(
                        f'animations.json {pair_label} field "{field}" must '
                        'be a non-empty top-level group id'
                    )
            source_group = pair.get('from')
            if isinstance(source_group, str) and source_group.strip():
                previous = source_groups.setdefault(source_group, str(key))
                if previous != str(key):
                    errors.append(
                        f'animations.json {label} source group '
                        f'"{source_group}" is assigned to both "{previous}" '
                        f'and "{key}"'
                    )
            destination_group = pair.get('to')
            if isinstance(destination_group, str) and destination_group.strip():
                previous = destination_groups.setdefault(
                    destination_group,
                    str(key),
                )
                if previous != str(key):
                    errors.append(
                        f'animations.json {label} destination group '
                        f'"{destination_group}" is assigned to both "{previous}" '
                        f'and "{key}"'
                    )

    transition = slide_cfg.get('transition')
    if not isinstance(transition, dict) or 'effect' not in transition:
        errors.append(
            f'animations.json {label} requires an explicit slide transition '
            'effect "morph"'
        )
    else:
        try:
            effect, options = normalize_transition_effect_request(
                transition.get('effect'),
                transition.get('effect_options'),
            )
        except ValueError:
            pass
        else:
            if effect != 'morph':
                errors.append(
                    f'animations.json {label} requires transition effect "morph"'
                )
            elif options.get('morph_by', 'object') != 'object':
                errors.append(
                    f'animations.json {label} requires Morph by object'
                )
    return errors


def _resolve_morph_pairs(
    slide_order: list[str],
    config: dict[str, Any],
) -> tuple[list[MorphPair], list[str]]:
    """Resolve sidecar Morph declarations against the actual slide order."""
    slides = config.get('slides', {})
    if not isinstance(slides, dict):
        return [], ['animations.json field "slides" must be an object']

    order_by_slide = {slide_name: index for index, slide_name in enumerate(slide_order)}
    pairs: list[MorphPair] = []
    errors: list[str] = []
    assignments: dict[str, dict[str, str]] = {}
    keys: dict[str, dict[str, str]] = {}
    declared_keys_by_destination: dict[str, set[str]] = {}

    for destination_slide, slide_cfg in slides.items():
        if not isinstance(slide_cfg, dict) or 'morph' not in slide_cfg:
            continue
        scope_errors = _morph_scope_errors(destination_slide, slide_cfg)
        if scope_errors:
            errors.extend(scope_errors)
            continue
        destination_index = order_by_slide.get(str(destination_slide))
        if destination_index is None:
            errors.append(
                'animations.json morph destination slide is missing: '
                f'{destination_slide}'
            )
            continue
        if destination_index == 0:
            errors.append(
                'animations.json first slide cannot declare an incoming Morph: '
                f'{destination_slide}'
            )
            continue

        morph = slide_cfg['morph']
        source_slide = str(morph['from'])
        expected_source = slide_order[destination_index - 1]
        if source_slide != expected_source:
            errors.append(
                f'animations.json slide "{destination_slide}" morph.from must '
                f'reference the immediately preceding slide "{expected_source}", '
                f'not "{source_slide}"'
            )
            continue

        declared_keys_by_destination[str(destination_slide)] = set(
            morph['pairs']
        )
        for key, pair in morph['pairs'].items():
            resolved = MorphPair(
                source_slide=source_slide,
                destination_slide=str(destination_slide),
                key=str(key),
                source_group_id=str(pair['from']),
                destination_group_id=str(pair['to']),
            )
            pair_conflict = False
            for slide_name, group_id in (
                (resolved.source_slide, resolved.source_group_id),
                (resolved.destination_slide, resolved.destination_group_id),
            ):
                slide_assignments = assignments.setdefault(slide_name, {})
                previous_key = slide_assignments.setdefault(group_id, resolved.key)
                if previous_key != resolved.key:
                    errors.append(
                        f'animations.json Morph group "{slide_name}/{group_id}" '
                        f'is assigned to both "{previous_key}" and "{resolved.key}"'
                    )
                    pair_conflict = True
                slide_keys = keys.setdefault(slide_name, {})
                previous_group = slide_keys.setdefault(resolved.key, group_id)
                if previous_group != group_id:
                    errors.append(
                        f'animations.json Morph key "{resolved.key}" maps to both '
                        f'"{slide_name}/{previous_group}" and '
                        f'"{slide_name}/{group_id}"'
                    )
                    pair_conflict = True
            if not pair_conflict:
                pairs.append(resolved)

    # A Morph between two disjoint ranges can still match their forced names,
    # even when the intervening transition has no explicit pairs of its own.
    defaults = config.get('defaults', {})
    transition = defaults.get('transition', {}) if isinstance(defaults, dict) else {}
    default_effect = transition.get('effect') if isinstance(transition, dict) else None
    for source_slide, destination_slide in zip(slide_order, slide_order[1:]):
        if source_slide not in keys or destination_slide not in keys:
            continue
        declared_keys = declared_keys_by_destination.get(destination_slide, set())
        if not declared_keys:
            slide = slides.get(destination_slide, {})
            transition = slide.get('transition', {}) if isinstance(slide, dict) else {}
            if not isinstance(transition, dict) or transition.get('effect', default_effect) != 'morph':
                continue
        shared_keys = keys[source_slide].keys() & keys[destination_slide].keys()
        unexpected_keys = sorted(shared_keys - declared_keys)
        if unexpected_keys:
            errors.append(
                f'animations.json slide "{destination_slide}" Morph would '
                'force undeclared adjacent key(s): '
                + ', '.join(f'"{key}"' for key in unexpected_keys)
            )
    return pairs, list(dict.fromkeys(errors))


def resolve_morph_pairs(
    slide_order: list[str],
    config: dict[str, Any] | None,
) -> tuple[MorphPair, ...]:
    """Return validated deterministic Morph pairs in authored order."""
    if not config:
        return ()
    pairs, errors = _resolve_morph_pairs(slide_order, config)
    if errors:
        raise ValueError('; '.join(errors))
    return tuple(pairs)


def morph_group_overrides(pairs: tuple[MorphPair, ...]) -> dict[str, set[str]]:
    """Include both Morph endpoints in the converter's addressable group set."""
    overrides: dict[str, set[str]] = {}
    for pair in pairs:
        overrides.setdefault(pair.source_slide, set()).add(pair.source_group_id)
        overrides.setdefault(pair.destination_slide, set()).add(pair.destination_group_id)
    return overrides


def validate_animation_config_errors(config: dict[str, Any]) -> list[str]:
    """Return fatal object-animation errors that must block export."""
    errors = _unknown_field_errors(
        config,
        frozenset({'version', 'defaults', 'slides'}),
        'top level',
    )
    defaults = config.get('defaults', {})
    if not isinstance(defaults, dict):
        errors.append('animations.json field "defaults" must be an object')
    else:
        errors.extend(
            _unknown_field_errors(
                defaults,
                frozenset({'transition', 'animation'}),
                'defaults',
            )
        )
        errors.extend(_animation_scope_errors(defaults, 'defaults'))

    slides = config.get('slides', {})
    if not isinstance(slides, dict):
        errors.append('animations.json field "slides" must be an object')
        return list(dict.fromkeys(errors))

    for slide_name, slide_cfg in slides.items():
        if not isinstance(slide_cfg, dict):
            errors.append(f'animations.json slide "{slide_name}" must be an object')
            continue
        errors.extend(
            _unknown_field_errors(
                slide_cfg,
                frozenset({'transition', 'animation', 'groups', 'morph'}),
                f'slide "{slide_name}"',
            )
        )
        errors.extend(
            _animation_scope_errors(slide_cfg, f'slide "{slide_name}"')
        )
        errors.extend(_animation_group_errors(slide_name, slide_cfg))
    errors.extend(_resolved_animation_parameter_errors(config))
    return list(dict.fromkeys(errors))


def _animation_scope_errors(scope: dict[str, Any], label: str) -> list[str]:
    if 'animation' not in scope:
        return []
    animation = scope['animation']
    if not isinstance(animation, dict):
        return [f'animations.json {label} field "animation" must be an object']

    errors = _unknown_field_errors(
        animation,
        frozenset({
            'effect',
            'effect_options',
            'duration',
            'stagger',
            'trigger',
            *ANIMATION_TIMING_OPTION_FIELDS,
            'after_effect',
            'sound',
        }),
        f'{label} animation',
    )
    effect_error = _animation_effect_error(animation, f'{label} animation')
    if effect_error:
        errors.append(effect_error)

    for field, allow_zero in (('duration', False), ('stagger', True)):
        if field not in animation:
            continue
        try:
            animation_seconds_to_milliseconds(
                animation[field],
                f'animations.json {label} animation {field}',
                allow_zero=allow_zero,
            )
        except ValueError as exc:
            errors.append(str(exc))

    if 'trigger' in animation:
        trigger_error = _animation_trigger_error(animation['trigger'], label)
        if trigger_error:
            errors.append(trigger_error)
    errors.extend(_animation_parameter_errors(animation, f'{label} animation'))
    return errors


def _animation_group_errors(
    slide_name: object,
    slide_cfg: dict[str, Any],
) -> list[str]:
    if 'groups' not in slide_cfg:
        return []
    groups = slide_cfg['groups']
    if not isinstance(groups, dict):
        return [
            f'animations.json slide "{slide_name}" field "groups" must be an object'
        ]

    errors: list[str] = []
    for group_id, group_cfg in groups.items():
        path = (
            f'slides[{json.dumps(str(slide_name), ensure_ascii=False)}]'
            f'.groups[{json.dumps(str(group_id), ensure_ascii=False)}]'
        )
        if not isinstance(group_cfg, dict):
            errors.append(f'animations.json {path} must be an object')
            continue

        if 'effects' not in group_cfg:
            errors.extend(
                _animation_effect_entry_errors(
                    group_cfg,
                    path,
                    require_effect=False,
                    target_group_id=str(group_id),
                )
            )
            continue

        extra_fields = sorted(set(group_cfg) - {'effects'})
        if extra_fields:
            rendered = ', '.join(repr(field) for field in extra_fields)
            errors.append(
                f'animations.json {path} cannot combine "effects" with '
                f'other group-level field(s): {rendered}'
            )
        effects = group_cfg['effects']
        if not isinstance(effects, list):
            errors.append(f'animations.json {path}.effects must be an array')
            continue
        if not effects:
            errors.append(
                f'animations.json {path}.effects must contain at least one effect'
            )
            continue
        for index, effect_cfg in enumerate(effects):
            effect_path = f'{path}.effects[{index}]'
            if not isinstance(effect_cfg, dict):
                errors.append(
                    f'animations.json {effect_path} must be an object'
                )
                continue
            errors.extend(
                _animation_effect_entry_errors(
                    effect_cfg,
                    effect_path,
                    require_effect=True,
                    target_group_id=str(group_id),
                )
            )
    return errors


def _animation_effect_entry_errors(
    effect_cfg: dict[str, Any],
    path: str,
    *,
    require_effect: bool,
    target_group_id: str,
) -> list[str]:
    """Validate one legacy group block or one ``effects[]`` row."""
    errors = _unknown_field_errors(
        effect_cfg,
        _GROUP_EFFECT_FIELDS,
        path,
    )
    effect_error = _animation_effect_error(effect_cfg, path, require_effect=require_effect)
    if effect_error:
        errors.append(effect_error)

    for field, allow_zero in (('duration', False), ('delay', True)):
        if field not in effect_cfg:
            continue
        try:
            animation_seconds_to_milliseconds(
                effect_cfg[field],
                f'animations.json {path}.{field}',
                allow_zero=allow_zero,
            )
        except ValueError as exc:
            errors.append(str(exc))

    if 'order' in effect_cfg:
        order = effect_cfg['order']
        if isinstance(order, bool) or not isinstance(order, int) or order <= 0:
            errors.append(
                f'animations.json {path}.order must be a positive integer: '
                f'{order!r}'
            )

    if 'trigger' in effect_cfg:
        trigger_error = _animation_trigger_error(effect_cfg['trigger'], path)
        if trigger_error:
            errors.append(trigger_error)

    if 'trigger_shape' in effect_cfg:
        trigger_shape = effect_cfg['trigger_shape']
        if not isinstance(trigger_shape, str) or not trigger_shape.strip():
            errors.append(
                f'animations.json {path}.trigger_shape must be a '
                f'non-empty group id: {trigger_shape!r}'
            )
        elif trigger_shape == target_group_id:
            errors.append(
                f'animations.json {path}.trigger_shape must reference '
                'a different group'
            )
        if effect_cfg.get('effect') == 'none':
            errors.append(
                f'animations.json {path}.trigger_shape cannot be used '
                'with effect "none"'
            )
        if (
            'trigger' in effect_cfg
            and effect_cfg.get('trigger') != 'on-click'
        ):
            errors.append(
                f'animations.json {path}.trigger_shape requires '
                'trigger "on-click" when trigger is explicit'
            )

    errors.extend(_animation_parameter_errors(effect_cfg, path))
    return errors


def _bounce_support_error(
    animation: dict[str, Any],
    label: str,
) -> str | None:
    """Return a writer-equivalent bounce support error for one resolved scope."""
    bounce_end = animation.get('bounce_end')
    if (
        isinstance(bounce_end, bool)
        or not isinstance(bounce_end, (int, float))
        or not math.isfinite(float(bounce_end))
        or float(bounce_end) <= 0
    ):
        return None
    try:
        effect, options = normalize_animation_effect_request(
            animation.get('effect', 'auto'),
            animation.get('effect_options'),
            allow_none=True,
            allow_modes=True,
        )
    except ValueError:
        return None
    if effect is None or effect in ANIMATION_MODES:
        return None
    if animation_effect_supports_bounce_end(effect, options):
        return None
    return (
        f'animations.json {label} effect {effect!r} has no behavior that '
        'supports bounce_end'
    )


def _resolved_animation_parameter_errors(config: dict[str, Any]) -> list[str]:
    """Validate effective animation parameters after sidecar inheritance."""
    defaults = config.get('defaults', {})
    default_animation: dict[str, Any] = {'effect': 'none'}
    if isinstance(defaults, dict):
        value = defaults.get('animation', {})
        if isinstance(value, dict):
            default_animation = resolve_slide_animation_config(
                default_animation,
                value,
            )

    errors: list[str] = []
    default_error = _bounce_support_error(default_animation, 'defaults animation')
    if default_error:
        errors.append(default_error)

    slides = config.get('slides', {})
    if not isinstance(slides, dict):
        return errors
    for slide_name, slide_cfg in slides.items():
        if not isinstance(slide_cfg, dict):
            continue
        slide_value = slide_cfg.get('animation', {})
        if not isinstance(slide_value, dict):
            continue
        slide_animation = resolve_slide_animation_config(
            default_animation,
            slide_value,
        )
        if _INHERITANCE_SENSITIVE_ANIMATION_FIELDS & set(slide_value):
            errors.extend(
                _animation_parameter_errors(
                    slide_animation,
                    f'slide "{slide_name}" animation',
                )
            )
            error = _bounce_support_error(
                slide_animation,
                f'slide "{slide_name}" animation',
            )
            if error:
                errors.append(error)

        groups = slide_cfg.get('groups', {})
        if not isinstance(groups, dict):
            continue
        for group_id, group_cfg in groups.items():
            if not isinstance(group_cfg, dict):
                continue
            path = (
                f'slides[{json.dumps(str(slide_name), ensure_ascii=False)}]'
                f'.groups[{json.dumps(str(group_id), ensure_ascii=False)}]'
            )
            try:
                effect_entries = animation_group_effect_entries(
                    group_cfg,
                    path=path,
                )
            except ValueError:
                continue
            for effect_path, effect_cfg in effect_entries:
                if not (
                    _INHERITANCE_SENSITIVE_ANIMATION_FIELDS
                    & set(effect_cfg)
                ):
                    continue
                inherited_group_animation = {
                    field: slide_animation[field]
                    for field in (
                        'effect',
                        'effect_options',
                        'duration',
                        *ANIMATION_TIMING_OPTION_FIELDS,
                        'after_effect',
                        'sound',
                    )
                    if field in slide_animation
                }
                group_animation = resolve_slide_animation_config(
                    inherited_group_animation,
                    effect_cfg,
                )
                errors.extend(_animation_parameter_errors(group_animation, effect_path))
                error = _bounce_support_error(
                    group_animation,
                    effect_path,
                )
                if error:
                    errors.append(error)
    return errors


def _declared_animation_sounds(
    config: dict[str, Any],
) -> tuple[tuple[str, object], ...]:
    """Return explicitly declared sidecar sound values with scope labels."""
    sounds: list[tuple[str, object]] = []
    defaults = config.get('defaults', {})
    if isinstance(defaults, dict):
        animation = defaults.get('animation', {})
        if isinstance(animation, dict) and 'sound' in animation:
            sounds.append(('defaults animation', animation['sound']))

    slides = config.get('slides', {})
    if not isinstance(slides, dict):
        return tuple(sounds)
    for slide_name, slide_cfg in slides.items():
        if not isinstance(slide_cfg, dict):
            continue
        animation = slide_cfg.get('animation', {})
        if isinstance(animation, dict) and 'sound' in animation:
            sounds.append((f'slide "{slide_name}" animation', animation['sound']))
        groups = slide_cfg.get('groups', {})
        if not isinstance(groups, dict):
            continue
        for group_id, group_cfg in groups.items():
            if not isinstance(group_cfg, dict):
                continue
            path = (
                f'slides[{json.dumps(str(slide_name), ensure_ascii=False)}]'
                f'.groups[{json.dumps(str(group_id), ensure_ascii=False)}]'
            )
            try:
                effect_entries = animation_group_effect_entries(
                    group_cfg,
                    path=path,
                )
            except ValueError:
                continue
            for effect_path, effect_cfg in effect_entries:
                if 'sound' in effect_cfg:
                    sounds.append((effect_path, effect_cfg['sound']))
    return tuple(sounds)


def _sound_payload_errors(path: Path, label: str) -> list[str]:
    try:
        validate_sound_payload(path.read_bytes(), path.suffix)
    except (OSError, ValueError) as exc:
        return [f'animations.json {label} invalid sound {path}: {exc}']
    return []


def _animation_sound_path_errors(
    project_path: Path,
    config: dict[str, Any],
    *,
    check_payload: bool = True,
) -> list[str]:
    """Validate declared animation sound files against the project root."""
    errors: list[str] = []
    project_root = project_path.resolve()
    for label, raw_sound in _declared_animation_sounds(config):
        if not isinstance(raw_sound, str) or not raw_sound.strip():
            continue
        sound_path = Path(raw_sound)
        if sound_path.suffix.lower() not in AUDIO_CONTENT_TYPES:
            errors.append(
                f'animations.json {label} sound must use .m4a, .mp3, or .wav'
            )
            continue
        if not sound_path.is_absolute():
            sound_path = project_root / sound_path
        sound_path = sound_path.resolve()
        if not sound_path.exists():
            errors.append(
                f'animations.json {label} sound file not found: {sound_path}'
            )
        elif not sound_path.is_file():
            errors.append(
                f'animations.json {label} sound path is not a regular file: '
                f'{sound_path}'
            )
        elif check_payload:
            errors.extend(_sound_payload_errors(sound_path, label))
    return errors


def _declared_transition_sounds(
    config: dict[str, Any],
) -> tuple[tuple[str, object], ...]:
    """Return explicitly declared non-null transition sound values."""
    sounds: list[tuple[str, object]] = []
    defaults = config.get('defaults', {})
    if isinstance(defaults, dict):
        transition = defaults.get('transition', {})
        if (
            isinstance(transition, dict)
            and transition.get('sound') is not None
        ):
            sounds.append(('defaults transition', transition['sound']))

    slides = config.get('slides', {})
    if not isinstance(slides, dict):
        return tuple(sounds)
    for slide_name, slide_cfg in slides.items():
        if not isinstance(slide_cfg, dict):
            continue
        transition = slide_cfg.get('transition', {})
        if (
            isinstance(transition, dict)
            and transition.get('sound') is not None
        ):
            sounds.append(
                (f'slide "{slide_name}" transition', transition['sound'])
            )
    return tuple(sounds)


def _transition_sound_path_errors(
    project_path: Path,
    config: dict[str, Any],
    *,
    check_payload: bool = True,
) -> list[str]:
    """Validate transition sounds as project-contained WAV files."""
    errors: list[str] = []
    project_root = project_path.resolve()
    for label, raw_sound in _declared_transition_sounds(config):
        if not isinstance(raw_sound, str) or not raw_sound.strip():
            continue
        sound_path = Path(raw_sound)
        if sound_path.is_absolute() or PureWindowsPath(raw_sound).drive:
            errors.append(
                f'animations.json {label} sound must be project-relative: '
                f'{raw_sound!r}'
            )
            continue
        if sound_path.suffix.lower() != '.wav':
            continue
        resolved_path = (project_root / sound_path).resolve()
        try:
            resolved_path.relative_to(project_root)
        except ValueError:
            errors.append(
                f'animations.json {label} sound escapes the project root: '
                f'{raw_sound!r}'
            )
            continue
        if not resolved_path.exists():
            errors.append(
                f'animations.json {label} sound file not found: {resolved_path}'
            )
        elif not resolved_path.is_file():
            errors.append(
                f'animations.json {label} sound path is not a regular file: '
                f'{resolved_path}'
            )
        elif check_payload:
            errors.extend(_sound_payload_errors(resolved_path, label))
    return errors


def _unreachable_entrances(rows: list[AnimationEffectRow]) -> list[str]:
    """Find initially hidden groups whose only controllers are also hidden."""
    first_seen: set[str] = set()
    controllers: dict[str, set[str | None]] = {}
    for row in rows:
        entrance = row.effect in ANIMATION_MODES or ANIMATIONS[row.effect]['category'] == 'entrance'
        if row.group_id not in first_seen:
            first_seen.add(row.group_id)
            if entrance:
                controllers[row.group_id] = set()
        if entrance and row.group_id in controllers:
            trigger = row.config.get('trigger_shape')
            controllers[row.group_id].add(trigger if isinstance(trigger, str) else None)

    # An ordinary entrance or any reachable controller breaks the dependency.
    hidden = set(controllers)
    while reachable := {group for group in hidden if controllers[group] - hidden}:
        hidden -= reachable
    return sorted(hidden)


def _morph_staging_errors(
    targets_by_slide: dict[str, list[GroupTarget]],
    pairs: list[MorphPair],
    slides: dict[str, Any],
    default_transition: str | None,
    override_transition: bool,
) -> list[str]:
    """Require each staged endpoint to be paired on its own Morph transition."""
    paired_from = {(pair.destination_slide, pair.source_group_id) for pair in pairs}
    paired_to = {(pair.destination_slide, pair.destination_group_id) for pair in pairs}
    errors: list[str] = []
    order = list(targets_by_slide)
    for source, destination in zip(order, order[1:]):
        slide = slides.get(destination, {})
        transition = slide.get('transition') if isinstance(slide, dict) else None
        effect = default_transition
        if not override_transition and isinstance(transition, dict):
            effect = transition.get('effect', effect)
        if effect != 'morph':
            continue
        for name, paired, side in ((source, paired_from, 'from'), (destination, paired_to, 'to')):
            for target in targets_by_slide[name]:
                if target.morph_staging and (destination, target.group_id) not in paired:
                    errors.append(
                        f'animations.json Morph staging group {name}/{target.group_id} '
                        f'must be explicitly paired in slide "{destination}" morph.pairs '
                        f'as "{side}"'
                    )
    return errors


def validate_animation_config(
    project_path: Path,
    config: dict[str, Any] | None = None,
    config_path: str | None = None,
    *,
    svg_files: list[Path] | None = None,
    default_transition: str | None = None,
    override_transition: bool = False,
    warn_anonymous: bool = True,
) -> list[str]:
    """Return sidecar-reference diagnostics for the selected SVG slides.

    Fatal field/type/value checks are owned by
    :func:`validate_animation_config_errors`. Anonymous groups are warnings;
    references to invalid sound files, missing slides/groups, and structural
    targets are fatal at export call sites. Slides omitted from a sparse
    sidecar inherit defaults. Export can supply a resolved deck transition
    (including "none") and override per-slide effects with a CLI request.
    """
    if config is None:
        config = load_animation_config(project_path, config_path)
    if not config and default_transition != 'morph':
        return []
    config = config or {}

    authored = not (project_path / ROUNDTRIP_AUTHORING_DIR).is_dir()
    warnings = _animation_sound_path_errors(project_path, config, check_payload=authored)
    warnings.extend(_transition_sound_path_errors(project_path, config, check_payload=authored))
    try:
        targets_by_slide, anonymous_groups = scan_project_targets(
            project_path,
            svg_files=svg_files,
            include_hidden=True,
        )
    except ET.ParseError as exc:
        return [*warnings, f"Cannot read SVG animation targets: {exc}"]
    if warn_anonymous:
        for item in anonymous_groups:
            warnings.append(f'{item} has no id and cannot be customized in animations.json')

    duplicates_by_slide: dict[str, tuple[str, ...]] = {}
    for slide_name, targets in targets_by_slide.items():
        duplicates = _duplicate_target_ids(targets)
        if duplicates:
            duplicates_by_slide[slide_name] = duplicates
    for slide_name, duplicates in duplicates_by_slide.items():
        warnings.append(_duplicate_target_error(slide_name, duplicates))

    known_slides = set(targets_by_slide)
    known_groups_by_slide: dict[str, dict[str, GroupTarget]] = {}
    for slide_name, slide_targets in targets_by_slide.items():
        ambiguous_ids = set(duplicates_by_slide.get(slide_name, ()))
        known_groups_by_slide[slide_name] = {
            target.group_id: target
            for target in slide_targets
            if target.group_id not in ambiguous_ids
        }
    default_animation: dict[str, Any] = {'effect': 'none'}
    defaults = config.get('defaults', {})
    if isinstance(defaults, dict):
        transition = defaults.get('transition')
        if default_transition is None and isinstance(transition, dict):
            default_transition = transition.get('effect')
        animation_value = defaults.get('animation', {})
        if isinstance(animation_value, dict):
            default_animation = resolve_slide_animation_config(
                default_animation,
                animation_value,
            )
    slides = config.get('slides', {})
    if not isinstance(slides, dict):
        return list(dict.fromkeys(warnings))
    for slide_name, slide_cfg in slides.items():
        if slide_name not in known_slides:
            warnings.append(f'animations.json references missing slide: {slide_name}')
            continue
        if not isinstance(slide_cfg, dict):
            continue

        slide_animation = default_animation
        animation_value = slide_cfg.get('animation', {})
        if isinstance(animation_value, dict):
            slide_animation = resolve_slide_animation_config(
                default_animation,
                animation_value,
            )
        slide_targets = targets_by_slide.get(slide_name, [])
        duplicate_ids = duplicates_by_slide.get(slide_name, ())
        ambiguous_ids = set(duplicate_ids)
        known_groups = known_groups_by_slide.get(slide_name, {})
        groups = slide_cfg.get('groups', {})
        if not isinstance(groups, dict):
            continue
        for group_id, group_cfg in groups.items():
            path = (
                f'slides[{json.dumps(str(slide_name), ensure_ascii=False)}]'
                f'.groups[{json.dumps(str(group_id), ensure_ascii=False)}]'
            )
            if group_id in ambiguous_ids:
                continue
            if group_id not in known_groups:
                warnings.append(
                    f'animations.json {path} references a missing group'
                )
                continue
            target = known_groups[group_id]
            if target.hidden_reason:
                warnings.append(
                    f'animations.json {path} references a group that is '
                    f'hidden, not exported ({target.hidden_reason})'
                )
                continue
            if not isinstance(group_cfg, dict):
                continue
            try:
                effect_entries = animation_group_effect_entries(
                    group_cfg,
                    path=path,
                )
            except ValueError:
                continue
            warned_static = False
            for effect_path, effect_cfg in effect_entries:
                # Field validation owns invalid effects. Still check independent target references.
                effect = effect_cfg.get('effect', slide_animation.get('effect', 'none'))
                if (
                    not warned_static and target.structurally_static and isinstance(effect, str)
                    and (effect in ANIMATIONS or effect in ANIMATION_MODES)
                ):
                    warnings.append(
                        f'animations.json {path} references a non-animatable '
                        'structural group'
                    )
                    warned_static = True
                trigger_shape = effect_cfg.get('trigger_shape')
                if (
                    not isinstance(trigger_shape, str)
                    or not trigger_shape.strip()
                ):
                    continue
                if effect == 'none' and 'effect' not in effect_cfg:
                    warnings.append(
                        f'animations.json {effect_path}.trigger_shape '
                        'requires an explicit or inherited animation effect '
                        '(currently resolves to "none")'
                    )
                if trigger_shape in ambiguous_ids:
                    warnings.append(
                        f'animations.json {effect_path}.trigger_shape '
                        f'references ambiguous group {trigger_shape!r}'
                    )
                    continue
                trigger_target = known_groups.get(trigger_shape)
                if trigger_target is None:
                    warnings.append(
                        f'animations.json {effect_path}.trigger_shape '
                        f'references missing group {trigger_shape!r}'
                    )
                elif trigger_target.hidden_reason:
                    warnings.append(
                        f'animations.json {effect_path}.trigger_shape '
                        f'references group {trigger_shape!r} that is hidden, '
                        f'not exported ({trigger_target.hidden_reason})'
                    )
                elif trigger_target.structurally_static:
                    warnings.append(
                        f'animations.json {effect_path}.trigger_shape '
                        f'references non-triggerable structural group '
                        f'{trigger_shape!r}'
                    )
                elif trigger_target.has_hyperlink:
                    warnings.append(
                        f'animations.json {effect_path}.trigger_shape '
                        f'references hyperlink-bearing group {trigger_shape!r}; '
                        'use an ordinary animation or a separate trigger'
                    )

        if authored and groups:
            try:
                rows = ordered_animation_effects(
                    [target.group_id for target in slide_targets if target.group_id in groups],
                    slide_name, groups, slide_animation.get('effect'),
                )
            except ValueError:
                # Group, effect and order errors already have paths in validate_animation_config_errors.
                continue
            unreachable = _unreachable_entrances(rows)
            if unreachable:
                warnings.append(
                    f'animations.json slide "{slide_name}" has an unreachable trigger_shape '
                    f'entrance cycle affecting {", ".join(unreachable)}. '
                    'Use an initially visible controller or a main-sequence entrance.'
                )

    morph_pairs, morph_errors = _resolve_morph_pairs(
        list(targets_by_slide),
        config,
    )
    warnings.extend(morph_errors)
    warnings.extend(_morph_staging_errors(
        targets_by_slide, morph_pairs, slides, default_transition, override_transition,
    ))
    root_primitives_by_slide: dict[str, dict[str, str]] = {}
    if morph_pairs:
        if svg_files is None:
            svg_files, _ = resolve_slide_svg_files(project_path)
        paths = {path.stem: path for path in svg_files}
    for pair in morph_pairs:
        for slide_name, group_id in (
            (pair.source_slide, pair.source_group_id),
            (pair.destination_slide, pair.destination_group_id),
        ):
            target = known_groups_by_slide.get(slide_name, {}).get(group_id)
            if target is None:
                # Only reparse an SVG when diagnosing a missing group.
                if slide_name not in root_primitives_by_slide and slide_name in paths:
                    root_primitives_by_slide[slide_name] = scan_root_primitives(paths[slide_name])
                primitive = root_primitives_by_slide.get(slide_name, {}).get(group_id)
                if primitive is not None:
                    warnings.append(
                        f'animations.json Morph endpoint {slide_name}/{group_id} '
                        f'is a root primitive ({primitive}), not a direct-root '
                        '<g>; wrap it in a group (drop a static role marker) '
                        'before pairing'
                    )
                else:
                    warnings.append(
                        'animations.json Morph references missing or ambiguous group: '
                        f'{slide_name}/{group_id}'
                    )
            elif target.hidden_reason:
                warnings.append(
                    f'animations.json Morph endpoint {slide_name}/{group_id} '
                    f'is hidden, not exported ({target.hidden_reason})'
                )
            elif target.structurally_static:
                warnings.append(
                    'animations.json Morph references structural group: '
                    f'{slide_name}/{group_id}'
                )
            elif (
                target.placeholder is not None
                and target.on_structured_page
                and _lock_structure_mode(project_path) != 'flat'
            ):
                warnings.append(
                    f'animations.json Morph endpoint {slide_name}/{group_id} '
                    f'is the placeholder slot {target.placeholder!r}: structured '
                    'export rewrites a slot into a layout placeholder, so it '
                    'cannot carry a Morph name; pair a Slide-local group instead'
                )
    return list(dict.fromkeys(warnings))


def _lock_structure_mode(project_path: Path) -> str | None:
    """Return ``spec_lock.md``'s ``pptx_structure.mode``, or None without one."""
    lock_path = project_path / 'spec_lock.md'
    try:
        text = lock_path.read_text(encoding='utf-8-sig')
    except OSError:
        return None
    section = re.search(
        r'^##[ \t]+pptx_structure[ \t]*$(?P<body>.*?)(?=^##[ \t]|\Z)',
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if section is None:
        return None
    mode = re.search(
        r'^-[ \t]+mode[ \t]*:[ \t]*([A-Za-z_-]+)',
        section.group('body'),
        flags=re.MULTILINE,
    )
    return mode.group(1).lower() if mode else None


def _content_group_ids(targets: list[GroupTarget]) -> list[str]:
    return [t.group_id for t in targets if not t.chrome and not t.hidden_reason]


def build_scaffold(project_path: Path, *, auto_plan: bool = False) -> dict[str, Any]:
    """Build an editable animation override scaffold from current SVGs.

    Chrome groups are omitted — layer/slide-number placeholder semantics are
    authoritative, followed by an explicit structural role. ``is_chrome_id``
    remains only for marker-free legacy SVGs. Listing static page framing in
    the scaffold would be pure noise. A ``defaults`` stub is emitted up front
    to remind the editor that deck-wide overrides exist and most pages should
    inherit them. With auto_plan, stagger only the named, visible content
    groups in SVG order. Leave unlisted targets and primitive fallbacks still.
    """
    transition_defaults = {
        'effect': 'fade',
        'duration': 0.4,
        'sound': None,
    }
    animation_defaults = {
        'effect': 'none',
        'duration': 0.5 if auto_plan else 0.4,
        'stagger': 0.2,
        'trigger': 'after-previous',
    }
    # Validation checks duplicate ids even on hidden groups.
    targets_by_slide, _anonymous = scan_project_targets(project_path, include_hidden=auto_plan)
    if auto_plan and not targets_by_slide:
        raise ValueError('No slide SVGs found. Author pages in svg_output/ before planning animations.')
    slides: dict[str, Any] = {}
    for slide_name, targets in targets_by_slide.items():
        _require_unique_target_ids(slide_name, targets)
        ids = _content_group_ids(targets)
        # With Previous delays use the beat start, not the preceding row.
        groups = {
            group_id: {
                'effect': 'entrance_fade',
                'trigger': 'with-previous',
                'order': index + 1,
                'delay': index * 0.25,
            } if auto_plan else {}
            for index, group_id in enumerate(ids)
        }
        slides[slide_name] = {'groups': groups}
    return {
        'version': 1,
        'defaults': {
            'transition': transition_defaults,
            'animation': animation_defaults,
        },
        'slides': slides,
    }


def _morph_page_index(value: object, positions: dict[str, int]) -> int:
    """Resolve an exact stem or a one-based position in the export roster."""
    if isinstance(value, str) and value in positions:
        return positions[value]
    if type(value) is int and 1 <= value <= len(positions):
        return value - 1
    raise ValueError(f'Unknown slide {value!r}: use an SVG stem or a position in 1..{len(positions)}')


def _morph_track(
    item: object, pages: list[str], positions: dict[str, int],
) -> tuple[str, list[str]]:
    """Bind one stable identity to exactly one endpoint on each page of a range."""
    if isinstance(item, str):
        item = {'id': item}
    if not isinstance(item, dict):
        raise ValueError('Each ids entry must be a group id or an endpoint object')
    fields = item.keys() - {'key'}
    if fields == {'id'}:
        ids = [item['id']] * len(pages)
    elif fields == {'from', 'to'}:
        if len(pages) != 2:
            raise ValueError('from/to requires two adjacent slides. Use endpoints for a longer range')
        ids = [item['from'], item['to']]
    elif fields == {'endpoints'} and isinstance(item['endpoints'], dict):
        endpoints = {}
        for ref, group_id in item['endpoints'].items():
            # JSON object keys are strings. Exact stems take priority over page numbers.
            if isinstance(ref, str) and ref not in positions and ref.isdecimal():
                ref = int(ref)
            index = _morph_page_index(ref, positions)
            if index in endpoints:
                raise ValueError(f'Duplicate endpoint for slide {index + 1}')
            endpoints[index] = group_id
        expected = [positions[page] for page in pages]
        if set(endpoints) != set(expected):
            raise ValueError(f'endpoints must cover exactly the slides in range {pages}')
        ids = [endpoints[index] for index in expected]
    else:
        raise ValueError('Use id, from/to or endpoints with an optional key in ids')
    if any(not isinstance(name, str) or not name.strip() for name in ids):
        raise ValueError('Each endpoint must be a non-empty group id')
    key = item.get('key', ids[0])
    if not isinstance(key, str):
        raise ValueError('Morph key must be a string')
    return key, ids


def _expand_morph_rules(rules: object, order: list[str]) -> dict[str, dict]:
    if not isinstance(rules, list) or not rules:
        raise ValueError('Expected a non-empty array of {range, ids} rules')
    positions = {name: index for index, name in enumerate(order)}
    additions: dict[str, dict] = {}
    for number, rule in enumerate(rules, 1):
        if not isinstance(rule, dict) or set(rule) != {'range', 'ids'}:
            raise ValueError(f'Rule {number} requires exactly range and ids')
        span = rule['range']
        if not isinstance(span, list) or len(span) != 2:
            raise ValueError(f'Rule {number} range must be [first, last]')
        start, end = (_morph_page_index(ref, positions) for ref in span)
        if start >= end:
            raise ValueError(f'Rule {number} range must include at least two slides in export order')
        if not isinstance(rule['ids'], list) or not rule['ids']:
            raise ValueError(f'Rule {number} ids must be a non-empty array')
        pages = order[start:end + 1]
        for item in rule['ids']:
            key, ids = _morph_track(item, pages, positions)
            for offset, destination in enumerate(pages[1:]):
                pairs = additions.setdefault(destination, {})
                if key in pairs:
                    raise ValueError(f'Rule {number}: duplicate Morph key {key!r} on {destination}')
                pairs[key] = {'from': ids[offset], 'to': ids[offset + 1]}
    return additions


def _check_morph_edits(
    svg_files: list[Path], config: dict[str, Any], additions: dict[str, dict],
) -> None:
    """Check only requested identities for native replacements and competing effects."""
    from .native_objects.marker_attributes import native_replacement_kind

    defaults = config.get('defaults', {}).get('animation', {})
    for index, path in enumerate(svg_files):
        incoming = {pair['to'] for pair in additions.get(path.stem, {}).values()}
        outgoing = set()
        if index + 1 < len(svg_files):
            outgoing = {pair['from'] for pair in additions.get(svg_files[index + 1].stem, {}).values()}
        if not incoming and not outgoing:
            continue
        slide = config['slides'].get(path.stem, {})
        groups = slide.get('groups', {})
        animation = resolve_slide_animation_config(defaults, slide.get('animation', {}))
        for raw_child in read_svg_root(path):
            child = effective_top_level(raw_child)
            name = child.get('id')
            if _tag_name(child) != 'g' or (name not in incoming and name not in outgoing):
                continue
            label = f'Morph endpoint {path.stem}/{name}'
            kind = native_replacement_kind(child)
            if kind in ('chart', 'table') or child.get('data-pptx-placeholder') is not None:
                raise ValueError(f'{label} cannot be a native chart, table or placeholder')
            role = child.get('data-pptx-role')
            chrome = is_static_page_frame(role, None) if role is not None else is_chrome_id(name)
            if chrome and name not in groups:
                continue
            for row in ordered_animation_effects([name], path.stem, groups, animation.get('effect')):
                category = 'entrance' if row.effect in ANIMATION_MODES else ANIMATIONS[row.effect]['category']
                after = row.config.get('after_effect', animation.get('after_effect'))
                if isinstance(after, dict):
                    after = after.get('type')
                if name in incoming and category == 'entrance':
                    raise ValueError(f'{label} conflicts with an entrance at {row.path}. Disable that entrance')
                if name in outgoing and (category == 'exit' or after in ('hide', 'hide-on-next-click')):
                    raise ValueError(f'{label} conflicts with an exit or hide at {row.path}. Keep the source visible')


def generate_morph_pairs(
    project_path: Path, rules: list[dict], *, duration: float | None = None, apply: bool = False,
) -> dict[str, Any]:
    """Preview destination fragments, optionally publishing the validated sparse merge."""
    svg_files = discover_slide_svgs(project_path / 'svg_output')
    if len(svg_files) < 2:
        raise ValueError('morph-pairs needs at least two SVG slides in svg_output/')
    order = [path.stem for path in svg_files]
    additions = _expand_morph_rules(rules, order)
    if duration is not None:
        duration = validate_seconds(duration, '--duration', allow_zero=False)
    path = default_config_path(project_path)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f'Expected a regular animations.json file: {path}')
    config = load_animation_config(project_path, reject_duplicates=True)
    if config is None:
        config = {'version': 1}
    errors = validate_transition_config(config)
    if errors:
        raise ValueError('; '.join(errors))
    slides = config.setdefault('slides', {})
    defaults = config.get('defaults', {}).get('transition', {})
    preview = {}
    for source, destination in zip(order, order[1:]):
        if destination not in additions:
            continue
        slide = slides.setdefault(destination, {})
        transition = slide.setdefault('transition', {})
        current = transition if 'effect' in transition else defaults
        if current.get('effect') == 'morph':
            options = current.get('effect_options') or {}
            if options.get('morph_by', 'object') != 'object':
                raise ValueError(f'{destination} already uses a non-object Morph transition')
        transition.update(effect='morph', effect_options={'morph_by': 'object'})
        if duration is not None:
            transition['duration'] = duration
        seconds = transition.get('duration', defaults.get('duration'))
        if seconds is not None and not 0 < float(seconds) * 1000 <= MAX_OOXML_MILLISECONDS:
            raise ValueError(f'{destination} needs a positive Morph duration within OOXML limits. Set --duration')
        morph = slide.setdefault('morph', {'from': source, 'pairs': {}})
        if morph['from'] != source:
            raise ValueError(f'{destination} morph.from conflicts with preceding slide {source}')
        for key, pair in additions[destination].items():
            if morph['pairs'].setdefault(key, pair) != pair:
                raise ValueError(f'Conflicting Morph key {key!r} on {destination}')
        preview[destination] = {'transition': transition, 'morph': morph}

    errors = validate_transition_config(config) + validate_animation_config_errors(config)
    if not errors:
        errors = validate_animation_config(project_path, config, svg_files=svg_files, warn_anonymous=False)
    if errors:
        raise ValueError('; '.join(dict.fromkeys(errors)))
    _check_morph_edits(svg_files, config, additions)
    if apply:
        write_atomic_json(path, config, indent=2)
    return {'slides': preview}


def build_group_listing(
    project_path: Path, *, include_hints: bool = False,
) -> tuple[list[str], list[str]]:
    """Return one compact line per slide: ``<slide>: id1, id2, id3``.

    Chrome groups are excluded from the main list — matches ``build_scaffold``'s
    policy so the listing reflects ordinary overrides while surfacing explicit
    chrome, structural layers, hidden groups, and hyperlink-bearing groups
    (which cannot serve as ``trigger_shape`` click sources). Returns
    ``(lines, anonymous_warnings)``. The CLI adds advisory granularity hints.
    """
    targets_by_slide, anonymous = scan_project_targets(project_path, include_hidden=True)
    lines: list[str] = []
    for slide_name, targets in targets_by_slide.items():
        _require_unique_target_ids(slide_name, targets)
        ids = _content_group_ids(targets)
        chrome_ids = [
            t.group_id
            for t in targets
            if t.chrome and not t.structurally_static and not t.hidden_reason
        ]
        structural_ids = [
            t.group_id
            for t in targets
            if t.structurally_static and not t.hidden_reason
        ]
        hyperlink_ids = [
            t.group_id
            for t in targets
            if t.has_hyperlink and not t.structurally_static and not t.hidden_reason
        ]
        hidden_ids = [t.group_id for t in targets if t.hidden_reason]
        if not ids:
            line = f'{slide_name}: (no animatable groups)'
        else:
            line = f'{slide_name}: {", ".join(ids)}'
        if chrome_ids:
            # Name what was dropped so an id like ``takeaway-rule`` is seen
            # as chrome-by-token rather than silently missing.
            line += f'  [chrome, animates only when named: {", ".join(chrome_ids)}]'
        if structural_ids:
            line += f'  [structural, never animatable: {", ".join(structural_ids)}]'
        if hyperlink_ids:
            line += f'  [hyperlink, not valid trigger_shape: {", ".join(hyperlink_ids)}]'
        if hidden_ids:
            line += f'  [hidden, not exported: {", ".join(hidden_ids)}]'
        if include_hints:
            if not ids:
                line += '  [hint: no-groups]'
            elif len(ids) == 1:
                line += '  [hint: single-group]'
            elif len(ids) > 12:
                line += f'  [hint: fragmented({len(ids)})]'
        lines.append(line)
    return lines, anonymous


_GENERIC_MORPH_IDS = frozenset({
    'title', 'subtitle', 'heading', 'headline', 'eyebrow', 'kicker', 'lead', 'standfirst',
    'content', 'body', 'main', 'copy', 'text', 'prose', 'summary', 'takeaway', 'conclusion',
    'left', 'right', 'top', 'bottom', 'center', 'column', 'columns', 'col', 'row', 'rows',
    'card', 'cards', 'panel', 'panels', 'box', 'grid', 'list', 'bullets', 'points', 'items',
    'chart', 'table', 'kpi', 'kpis', 'metric', 'metrics', 'data', 'stats', 'figure', 'figures',
    'diagram', 'timeline', 'funnel', 'process', 'steps', 'stage', 'stages', 'matrix', 'quadrant',
    'quote', 'caption', 'note', 'notes', 'callout', 'cta', 'section', 'divider', 'badge', 'tag', 'tags',
    'hero', 'visual', 'image', 'photo', 'picture', 'gallery', 'media', 'icon', 'icons',
})


def _parse_group_bounds(elem: ET.Element) -> tuple[float, float, float, float] | None:
    """Read group bounds from data-pptx-bounds, or fall back to its sole framed image/svg/rect."""
    raw = (elem.get('data-pptx-bounds') or '').split()
    if len(raw) == 4:
        try:
            vals = tuple(float(v) for v in raw)
            if vals[2] > 0 and vals[3] > 0 and all(math.isfinite(v) for v in vals):
                return vals
        except ValueError:
            pass
    boxes: list[tuple[float, float, float, float]] = []
    for node in elem.iter():
        tag = _tag_name(node)
        if tag in ('image', 'svg', 'rect') and node.get('width') and node.get('height'):
            try:
                x = float(node.get('x', '0'))
                y = float(node.get('y', '0'))
                w = float(node.get('width', '0'))
                h = float(node.get('height', '0'))
                if w > 0 and h > 0 and all(math.isfinite(v) for v in (x, y, w, h)):
                    boxes.append((x, y, w, h))
            except ValueError:
                pass
        elif tag == 'circle' and node.get('r'):
            try:
                cx = float(node.get('cx', '0'))
                cy = float(node.get('cy', '0'))
                r = float(node.get('r', '0'))
                if r > 0 and all(math.isfinite(v) for v in (cx, cy, r)):
                    boxes.append((cx - r, cy - r, 2 * r, 2 * r))
            except ValueError:
                pass
    if len(boxes) == 1:
        return boxes[0]
    return None


def _group_image_names(elem: ET.Element) -> tuple[str, ...]:
    """Return ordered unique non-icon raster/SVG image basenames referenced inside ``elem``."""
    names: list[str] = []
    for node in elem.iter():
        if _tag_name(node) != 'image':
            continue
        href = (node.get('href') or node.get('{http://www.w3.org/1999/xlink}href') or '').strip()
        if not href or href.startswith('data:') or '/icons/' in href or href.startswith('../icons/'):
            continue
        basename = Path(href.split('?', 1)[0].split('#', 1)[0]).name
        if basename and basename not in names:
            names.append(basename)
    return tuple(names)


def _group_has_text(elem: ET.Element) -> bool:
    return any(_tag_name(node) == 'text' and ''.join(node.itertext()).strip() for node in elem.iter())


def _bounds_moved(
    src: tuple[float, float, float, float] | None,
    dst: tuple[float, float, float, float] | None,
    *,
    min_delta: float = 12.0,
) -> bool:
    if src is None or dst is None:
        return False
    return any(abs(a - b) >= min_delta for a, b in zip(src, dst))


def _is_generic_morph_id(group_id: str) -> bool:
    lower = group_id.lower()
    if lower in _GENERIC_MORPH_IDS:
        return True
    tokens = [t for t in re.split(r'[-_]', lower) if t and not t.isdigit()]
    return not tokens or all(t in _GENERIC_MORPH_IDS for t in tokens)


def discover_morph_candidates(
    project_path: Path,
    *,
    svg_files: list[Path] | None = None,
) -> list[MorphCandidate]:
    """Discover high-precision cross-slide Morph candidates between adjacent slides.

    Candidates are strictly advisory (never written into ``animations.json``
    automatically). Eligible endpoints exclude chrome, structural layers, hidden
    groups, structured layout placeholders, duplicate IDs, and native chart or
    table replacement containers.
    """
    if svg_files is None:
        svg_files, error = resolve_slide_svg_files(project_path)
        if error or len(svg_files) < 2:
            return []
    elif len(svg_files) < 2:
        return []

    targets_by_slide, _ = scan_project_targets(project_path, svg_files=svg_files, include_hidden=True)
    flat_lock = _lock_structure_mode(project_path) == 'flat'
    elems_by_slide: dict[str, dict[str, ET.Element]] = {}
    for svg_path in svg_files:
        root = read_svg_root(svg_path)
        slide_elems: dict[str, ET.Element] = {}
        for raw_child in root:
            child = effective_top_level(raw_child)
            if _tag_name(child) != 'g':
                continue
            gid = usable_animation_group_id(child.get('id'))
            if gid and gid not in slide_elems:
                slide_elems[gid] = child
        elems_by_slide[svg_path.stem] = slide_elems

    slide_names = [p.stem for p in svg_files if p.stem in targets_by_slide]
    candidates: list[MorphCandidate] = []

    for src_name, dst_name in zip(slide_names, slide_names[1:]):
        def _eligible(name: str) -> list[dict[str, Any]]:
            targets = targets_by_slide.get(name, [])
            dups = set(_duplicate_target_ids(targets))
            out: list[dict[str, Any]] = []
            for target in targets:
                if (
                    target.group_id in dups
                    or target.chrome
                    or target.structurally_static
                    or target.hidden_reason
                ):
                    continue
                if target.placeholder is not None and target.on_structured_page and not flat_lock:
                    continue
                elem = elems_by_slide.get(name, {}).get(target.group_id)
                if elem is None:
                    continue
                if elem.get('data-pptx-replace-with') in ('chart', 'table'):
                    continue
                images = _group_image_names(elem)
                bounds = _parse_group_bounds(elem)
                has_text = _group_has_text(elem)
                kind = 'picture' if images else ('text' if has_text else 'shape')
                out.append({
                    'target': target,
                    'id': target.group_id,
                    'images': images,
                    'bounds': bounds,
                    'kind': kind,
                    'staged': target.morph_staging,
                })
            return out

        src_items = _eligible(src_name)
        dst_items = _eligible(dst_name)
        if not src_items or not dst_items:
            continue
        used_src: set[str] = set()
        used_dst: set[str] = set()

        # Pass 1: exact shared image set with meaningful geometry change (or staging).
        for s in src_items:
            if not s['images']:
                continue
            best = None
            for d in dst_items:
                if d['id'] in used_dst or d['images'] != s['images']:
                    continue
                if not (s['staged'] or d['staged'] or _bounds_moved(s['bounds'], d['bounds'])):
                    continue
                prio = (0 if s['id'] == d['id'] else 1, 0 if (s['staged'] or d['staged']) else 1)
                if best is None or prio < best[0]:
                    best = (prio, d)
            if best is not None:
                d = best[1]
                used_src.add(s['id'])
                used_dst.add(d['id'])
                reason = 'staged-image' if (s['staged'] or d['staged']) else 'shared-image'
                candidates.append(MorphCandidate(
                    source_slide=src_name,
                    destination_slide=dst_name,
                    source_group_id=s['id'],
                    destination_group_id=d['id'],
                    reason=reason,
                    detail=', '.join(s['images']),
                    source_bounds=s['bounds'],
                    destination_bounds=d['bounds'],
                ))

        # Pass 2: remaining explicit morph-staging groups matched by same ID or compatible kind.
        for s in src_items:
            if s['id'] in used_src:
                continue
            for d in dst_items:
                if d['id'] in used_dst:
                    continue
                if not (s['staged'] or d['staged']):
                    continue
                if s['kind'] != d['kind']:
                    continue
                if s['id'] == d['id'] or (s['staged'] and not d['staged']) or (d['staged'] and not s['staged']):
                    # Require shared ID or unambiguous single eligible partner of same kind when staged without image.
                    if s['id'] != d['id']:
                        same_kind_dst = [x for x in dst_items if x['id'] not in used_dst and x['kind'] == s['kind']]
                        same_kind_src = [x for x in src_items if x['id'] not in used_src and x['kind'] == s['kind']]
                        if len(same_kind_dst) != 1 or len(same_kind_src) != 1:
                            continue
                    used_src.add(s['id'])
                    used_dst.add(d['id'])
                    candidates.append(MorphCandidate(
                        source_slide=src_name,
                        destination_slide=dst_name,
                        source_group_id=s['id'],
                        destination_group_id=d['id'],
                        reason='morph-staging',
                        detail=s['kind'],
                        source_bounds=s['bounds'],
                        destination_bounds=d['bounds'],
                    ))
                    break

        # Pass 3: non-image pure shape groups sharing a specific (non-generic) ID with clear motion.
        for s in src_items:
            if s['id'] in used_src or s['kind'] != 'shape' or _is_generic_morph_id(s['id']):
                continue
            for d in dst_items:
                if d['id'] in used_dst or d['kind'] != 'shape' or d['id'] != s['id']:
                    continue
                if not _bounds_moved(s['bounds'], d['bounds']):
                    continue
                used_src.add(s['id'])
                used_dst.add(d['id'])
                candidates.append(MorphCandidate(
                    source_slide=src_name,
                    destination_slide=dst_name,
                    source_group_id=s['id'],
                    destination_group_id=d['id'],
                    reason='shared-shape-id',
                    detail='shape',
                    source_bounds=s['bounds'],
                    destination_bounds=d['bounds'],
                ))
                break

    return candidates


def format_morph_candidates(candidates: list[MorphCandidate]) -> list[str]:
    """Format advisory Morph candidates as compact lines for CLI output."""
    if not candidates:
        return []
    lines = ['[morph-candidates] Review adjacent pairs for transition="morph" + morph.pairs:']
    for c in candidates:
        delta = ''
        if c.source_bounds and c.destination_bounds:
            sw, sh = round(c.source_bounds[2]), round(c.source_bounds[3])
            dw, dh = round(c.destination_bounds[2]), round(c.destination_bounds[3])
            sx, sy = round(c.source_bounds[0]), round(c.source_bounds[1])
            dx, dy = round(c.destination_bounds[0]), round(c.destination_bounds[1])
            delta = f', ({sx},{sy} {sw}x{sh}) -> ({dx},{dy} {dw}x{dh})'
        lines.append(
            f'  {c.source_slide} -> {c.destination_slide}: '
            f'{c.source_group_id} -> {c.destination_group_id} ({c.reason}: {c.detail}{delta})'
        )
    return lines


def write_scaffold(
    project_path: Path,
    output_path: str | None = None,
    *,
    force: bool = False,
    auto_plan: bool = False,
) -> Path:
    """Write ``animations.json`` scaffold and return its path."""
    if output_path:
        path = Path(output_path)
    else:
        path = default_config_path(project_path)
    if output_path and not path.is_absolute():
        path = project_path / path
    if path.exists() and not force:
        raise FileExistsError(f'Animation config already exists: {path}')

    scaffold = build_scaffold(project_path, auto_plan=auto_plan)
    path.write_text(
        json.dumps(scaffold, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )
    return path
