#!/usr/bin/env python3
"""
PPT Master - DrawingML Preset Shape Semantics

Load and validate the bundled Office-category and authoring-use catalog for
DrawingML preset shapes.

Usage:
    Import get_preset_shape_semantics from pptx_shapes.semantics.

Examples:
    catalog = get_preset_shape_semantics()
    arrow = catalog.describe("rightArrow")

Dependencies:
    None (only uses standard library and local PPT Master modules)
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Sequence

from .errors import PresetShapeDataError, UnknownPresetShapeError
from .registry import get_preset_registry


BUNDLED_SEMANTICS_PATH = (
    Path(__file__).resolve().parent / "data" / "presetShapeSemantics.json"
)

SEMANTIC_ROLES = (
    "field",
    "carrier",
    "node",
    "edge",
    "spine",
    "boundary",
    "callout",
    "label",
    "symbol",
    "control",
    "accent",
)
SEMANTIC_RELATIONSHIPS = (
    "none",
    "membership",
    "order",
    "link",
    "hierarchy",
    "contrast",
    "convergence",
    "cycle",
    "overlap",
    "annotation",
    "flow",
    "literal",
    "navigation",
)
SEMANTIC_DIRECTIONALITY = (
    "none",
    "horizontal",
    "vertical",
    "diagonal",
    "bidirectional",
    "multidirectional",
    "bent",
    "curved",
    "radial",
    "callout",
)
SEMANTIC_ASPECTS = (
    "flexible",
    "wide",
    "tall",
    "square",
    "linear",
)
SEMANTIC_TEXT_CAPACITIES = ("none", "short", "medium", "high")
SEMANTIC_VISUAL_WEIGHTS = ("quiet", "moderate", "strong", "emblematic")
SEMANTIC_SCOPES = ("general", "literal", "flowchart", "navigation")

_QUERY_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+|[^\W_]+")
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_CJK_CHAR_RE = re.compile(r"[\u3400-\u9fff]")
_QUERY_STOP_WORDS = frozenset({
    "a",
    "an",
    "and",
    "for",
    "of",
    "or",
    "the",
    "to",
    "with",
})

# High-signal English synonyms and Chinese preset/structure terms expanded only
# during semantic search (keeping presetShapeSemantics.json strictly English).
_SEARCH_ALIASES: dict[str, tuple[tuple[str, ...], ...]] = {
    # English synonyms
    "flywheel": (("circular", "arrow"), ("blockarc",)),
    "loop": (("loop",), ("cycle",), ("circular", "arrow")),
    "ring": (("ring",), ("donut",), ("blockarc",), ("circular", "arrow")),
    "pipeline": (("chevron",), ("homeplate",), ("arrow",)),
    "timeline": (("chevron",), ("homeplate",), ("arrow",)),
    "pyramid": (("trapezoid",), ("triangle",)),
    "shield": (("homeplate",), ("pentagon",)),
    "chamfer": (("snip",), ("bevel",)),
    "capsule": (("roundrect",),),
    "pill": (("roundrect",),),
    # Chinese terms
    "飞轮": (("circular", "arrow"), ("blockarc",)),
    "环形箭头": (("circular", "arrow"),),
    "循环箭头": (("circular", "arrow"),),
    "顺时针": (("circulararrow",),),
    "逆时针": (("leftcirculararrow",),),
    "弯箭头": (("circular", "arrow"), ("curved", "arrow"), ("swoosharrow",)),
    "弯曲箭头": (("circular", "arrow"), ("curved", "arrow"), ("swoosharrow",)),
    "弧形箭头": (("circular", "arrow"), ("curved", "arrow"), ("swoosharrow",)),
    "转弯箭头": (("bent", "arrow"), ("uturnarrow",)),
    "折返箭头": (("bent", "arrow"), ("uturnarrow",)),
    "折线箭头": (("bentarrow",), ("bentuparrow",)),
    "掉头箭头": (("uturnarrow",),),
    "块状箭头": (("block", "arrows"),),
    "粗箭头": (("block", "arrows"),),
    "双向箭头": (
        ("leftrightarrow",),
        ("updownarrow",),
        ("leftrightcirculararrow",),
    ),
    "箭头": (("arrow",),),
    "闭环": (("cycle",), ("circular", "arrow"), ("blockarc",)),
    "循环": (("cycle",), ("circular", "arrow"), ("blockarc",)),
    "周期": (("cycle",), ("circular", "arrow")),
    "弧段": (("blockarc",), ("arc",)),
    "弧形": (("blockarc",), ("arc",), ("circular", "arrow")),
    "圆弧": (("blockarc",), ("arc",)),
    "扇形": (("pie",), ("piewedge",)),
    "圆环": (("donut",), ("blockarc",), ("circular", "arrow")),
    "环形": (("donut",), ("blockarc",), ("circular", "arrow")),
    "燕尾": (("chevron",), ("homeplate",)),
    "流程": (("chevron",), ("homeplate",), ("flowchart",)),
    "阶段": (("chevron",), ("homeplate",)),
    "梯形": (("trapezoid",),),
    "金字塔": (("trapezoid",), ("triangle",)),
    "切角": (("snip",),),
    "斜角": (("snip",), ("bevel",)),
    "圆角": (("roundrect",), ("round",)),
    "中括号": (("bracket",),),
    "括号": (("bracket",),),
    "花括号": (("brace",),),
    "大括号": (("brace",),),
    "标注": (("callout",),),
    "引线": (("callout",),),
    "气泡": (("callout",),),
    "连接线": (("connector",),),
    "连接符": (("connector",),),
    "连线": (("connector",),),
    "星形": (("star",),),
    "徽章": (("star",), ("seal",), ("plaque",)),
    "丝带": (("ribbon",),),
    "横幅": (("ribbon",),),
    "菱形": (("diamond",),),
    "平行四边形": (("parallelogram",),),
    "六边形": (("hexagon",),),
    "八边形": (("octagon",),),
    "齿轮": (("gear",),),
    "漏斗": (("funnel",),),
    "圆柱": (("can",),),
    "立方体": (("cube",),),
}
_CJK_ALIAS_KEYS = tuple(
    sorted(
        (key for key in _SEARCH_ALIASES if _CJK_CHAR_RE.search(key)),
        key=len,
        reverse=True,
    )
)


class PresetShapeSemantics:
    """Read-only semantic catalog aligned exactly with the preset registry."""

    def __init__(self, payload: object, expected_names: Sequence[str]) -> None:
        root = _require_dict(payload, "catalog")
        self.schema = _require_string(root.get("schema"), "catalog.schema")
        self.sources = tuple(
            _require_dict(item, f"catalog.sources[{index}]")
            for index, item in enumerate(
                _require_list(root.get("sources"), "catalog.sources")
            )
        )

        categories = _require_list(
            root.get("office_categories"),
            "catalog.office_categories",
        )
        self._categories: list[dict[str, object]] = []
        self._category_by_id: dict[str, dict[str, object]] = {}
        for index, raw_category in enumerate(categories):
            label = f"catalog.office_categories[{index}]"
            category = _require_dict(raw_category, label)
            _reject_unknown_fields(category, label, {"id", "label", "summary"})
            category_id = _require_string(category.get("id"), f"{label}.id")
            if category_id in self._category_by_id:
                raise PresetShapeDataError(
                    f"Duplicate Office shape category: {category_id!r}"
                )
            normalized = {
                "id": category_id,
                "label": _require_string(category.get("label"), f"{label}.label"),
                "summary": _require_string(
                    category.get("summary"),
                    f"{label}.summary",
                ),
            }
            self._categories.append(normalized)
            self._category_by_id[category_id] = normalized

        groups = _require_list(root.get("groups"), "catalog.groups")
        self._groups: list[dict[str, object]] = []
        self._preset_semantics: dict[str, dict[str, object]] = {}
        group_ids: set[str] = set()
        for index, raw_group in enumerate(groups):
            group = self._normalize_group(raw_group, index)
            group_id = str(group["id"])
            if group_id in group_ids:
                raise PresetShapeDataError(
                    f"Duplicate preset semantic group: {group_id!r}"
                )
            group_ids.add(group_id)
            self._groups.append(group)
            presets = group["presets"]
            assert isinstance(presets, dict)
            for preset_name, preset_details in presets.items():
                if preset_name in self._preset_semantics:
                    raise PresetShapeDataError(
                        f"Preset appears in multiple semantic groups: {preset_name!r}"
                    )
                details = dict(group)
                details.pop("presets")
                details["preset"] = preset_name
                details.update(preset_details)
                details["recommended_for"] = _merge_strings(
                    group["recommended_for"],
                    preset_details.get("recommended_for", ()),
                )
                details["avoid_for"] = _merge_strings(
                    group["avoid_for"],
                    preset_details.get("avoid_for", ()),
                )
                self._preset_semantics[preset_name] = details

        expected = set(expected_names)
        actual = set(self._preset_semantics)
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        if missing or extra:
            raise PresetShapeDataError(
                "Preset semantic catalog differs from ShapeTypeValues: "
                f"missing={missing}, extra={extra}"
            )

    @classmethod
    def bundled(cls) -> PresetShapeSemantics:
        """Load the semantic catalog shipped with PPT Master."""

        try:
            payload = json.loads(BUNDLED_SEMANTICS_PATH.read_text(encoding="utf-8"))
        except OSError as exc:
            raise PresetShapeDataError(
                f"Cannot read preset semantic catalog: {exc}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise PresetShapeDataError(
                "Invalid preset semantic JSON at "
                f"line {exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc
        return cls(payload, get_preset_registry().names)

    @property
    def preset_count(self) -> int:
        """Return the number of catalogued presets."""

        return len(self._preset_semantics)

    def describe(self, preset: str) -> dict[str, object]:
        """Return the resolved semantic record for one preset."""

        try:
            return dict(self._preset_semantics[preset])
        except KeyError as exc:
            raise UnknownPresetShapeError(
                f"Unknown DrawingML preset shape: {preset!r}"
            ) from exc

    def grouped(self, search: str = "") -> dict[str, object]:
        """Return a compact Office/group index and matching preset names."""

        query_clauses = _query_clauses(search)
        category_payloads: list[dict[str, object]] = []
        for category in self._categories:
            group_payloads: list[dict[str, object]] = []
            for group in self._groups:
                if group["office_category"] != category["id"]:
                    continue
                presets = group["presets"]
                assert isinstance(presets, dict)
                matching_presets = []
                group_words = _search_words(
                    {
                        key: value
                        for key, value in group.items()
                        if key not in ("presets", "avoid_for")
                    }
                )
                group_matches = _matches_words(group_words, query_clauses)
                for name, details in presets.items():
                    if query_clauses and not group_matches:
                        preset_words = group_words | _search_words(
                            {
                                "preset": name,
                                "exact_preset": name.casefold(),
                                **{
                                    key: value
                                    for key, value in details.items()
                                    if key not in ("avoid_for", "adjustment_notes")
                                },
                            }
                        )
                        if not _matches_words(preset_words, query_clauses):
                            continue
                    matching_presets.append(name)
                if not matching_presets:
                    continue
                recommended_for = group["recommended_for"]
                assert isinstance(recommended_for, tuple)
                group_payload = {
                    "id": group["id"],
                    "label": group["label"],
                    "scope": group["scope"],
                    "intent": recommended_for[0],
                    "presets": matching_presets,
                }
                group_payloads.append(group_payload)
            if group_payloads:
                category_payloads.append({**category, "groups": group_payloads})
        return {
            "schema": self.schema,
            "sources": [dict(source) for source in self.sources],
            "preset_count": sum(
                len(group["presets"])
                for category in category_payloads
                for group in category["groups"]
            ),
            "search": search,
            "office_categories": category_payloads,
        }

    def _normalize_group(
        self,
        raw_group: object,
        index: int,
    ) -> dict[str, object]:
        label = f"catalog.groups[{index}]"
        group = _require_dict(raw_group, label)
        _reject_unknown_fields(
            group,
            label,
            {
                "id",
                "label",
                "office_category",
                "scope",
                "roles",
                "relationships",
                "directionality",
                "aspects",
                "text_capacity",
                "visual_weight",
                "literal_only",
                "recommended_for",
                "avoid_for",
                "presets",
            },
        )
        category_id = _require_string(
            group.get("office_category"),
            f"{label}.office_category",
        )
        if category_id not in self._category_by_id:
            raise PresetShapeDataError(
                f"{label} references unknown Office category {category_id!r}"
            )
        scope = _require_choice(group.get("scope"), f"{label}.scope", SEMANTIC_SCOPES)
        roles = _require_choices(group.get("roles"), f"{label}.roles", SEMANTIC_ROLES)
        relationships = _require_choices(
            group.get("relationships"),
            f"{label}.relationships",
            SEMANTIC_RELATIONSHIPS,
        )
        directionality = _require_choices(
            group.get("directionality"),
            f"{label}.directionality",
            SEMANTIC_DIRECTIONALITY,
        )
        aspects = _require_choices(
            group.get("aspects"),
            f"{label}.aspects",
            SEMANTIC_ASPECTS,
        )
        presets = _require_dict(group.get("presets"), f"{label}.presets")
        if not presets:
            raise PresetShapeDataError(f"{label}.presets must not be empty")
        normalized_presets: dict[str, dict[str, object]] = {}
        for preset_name, raw_details in presets.items():
            preset_label = f"{label}.presets[{preset_name!r}]"
            details = _require_dict(raw_details, preset_label)
            _reject_unknown_fields(
                details,
                preset_label,
                {
                    "intent",
                    "scope",
                    "roles",
                    "relationships",
                    "directionality",
                    "aspects",
                    "text_capacity",
                    "visual_weight",
                    "literal_only",
                    "recommended_for",
                    "avoid_for",
                    "adjustment_notes",
                },
            )
            normalized_details: dict[str, object] = {
                "intent": _require_string(
                    details.get("intent"),
                    f"{preset_label}.intent",
                )
            }
            repeated_choices = {
                "roles": SEMANTIC_ROLES,
                "relationships": SEMANTIC_RELATIONSHIPS,
                "directionality": SEMANTIC_DIRECTIONALITY,
                "aspects": SEMANTIC_ASPECTS,
            }
            for field, choices in repeated_choices.items():
                if field in details:
                    normalized_details[field] = _require_choices(
                        details[field],
                        f"{preset_label}.{field}",
                        choices,
                    )
            single_choices = {
                "scope": SEMANTIC_SCOPES,
                "text_capacity": SEMANTIC_TEXT_CAPACITIES,
                "visual_weight": SEMANTIC_VISUAL_WEIGHTS,
            }
            for field, choices in single_choices.items():
                if field in details:
                    normalized_details[field] = _require_choice(
                        details[field],
                        f"{preset_label}.{field}",
                        choices,
                    )
            if "literal_only" in details:
                normalized_details["literal_only"] = _require_bool(
                    details["literal_only"],
                    f"{preset_label}.literal_only",
                )
            for field in ("recommended_for", "avoid_for"):
                if field in details:
                    normalized_details[field] = _require_string_list(
                        details[field],
                        f"{preset_label}.{field}",
                    )
            if "adjustment_notes" in details:
                normalized_details["adjustment_notes"] = _require_string(
                    details["adjustment_notes"],
                    f"{preset_label}.adjustment_notes",
                )
            normalized_presets[preset_name] = normalized_details
        recommended_for = _require_string_list(
            group.get("recommended_for"),
            f"{label}.recommended_for",
        )
        avoid_for = _require_string_list(
            group.get("avoid_for"),
            f"{label}.avoid_for",
        )
        if not recommended_for or not avoid_for:
            raise PresetShapeDataError(
                f"{label}.recommended_for and avoid_for must not be empty"
            )
        return {
            "id": _require_string(group.get("id"), f"{label}.id"),
            "label": _require_string(group.get("label"), f"{label}.label"),
            "office_category": category_id,
            "office_category_label": self._category_by_id[category_id]["label"],
            "scope": scope,
            "roles": roles,
            "relationships": relationships,
            "directionality": directionality,
            "aspects": aspects,
            "text_capacity": _require_choice(
                group.get("text_capacity"),
                f"{label}.text_capacity",
                SEMANTIC_TEXT_CAPACITIES,
            ),
            "visual_weight": _require_choice(
                group.get("visual_weight"),
                f"{label}.visual_weight",
                SEMANTIC_VISUAL_WEIGHTS,
            ),
            "literal_only": _require_bool(
                group.get("literal_only"),
                f"{label}.literal_only",
            ),
            "recommended_for": recommended_for,
            "avoid_for": avoid_for,
            "presets": normalized_presets,
        }

@lru_cache(maxsize=1)
def get_preset_shape_semantics() -> PresetShapeSemantics:
    """Return the process-wide, lazily loaded bundled semantic catalog."""

    return PresetShapeSemantics.bundled()


def _require_dict(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise PresetShapeDataError(f"{label} must be a JSON object")
    return value


def _reject_unknown_fields(
    value: dict[str, object],
    label: str,
    allowed: set[str],
) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise PresetShapeDataError(
            f"{label} contains unsupported fields: {', '.join(unknown)}"
        )


def _require_list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise PresetShapeDataError(f"{label} must be a JSON array")
    return value


def _require_string(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PresetShapeDataError(f"{label} must be a non-empty string")
    return value.strip()


def _require_bool(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise PresetShapeDataError(f"{label} must be a boolean")
    return value


def _require_choice(value: object, label: str, choices: Sequence[str]) -> str:
    text = _require_string(value, label)
    if text not in choices:
        raise PresetShapeDataError(
            f"{label} must be one of {', '.join(choices)}; got {text!r}"
        )
    return text


def _require_choices(
    value: object,
    label: str,
    choices: Sequence[str],
) -> tuple[str, ...]:
    values = _require_string_list(value, label)
    if not values:
        raise PresetShapeDataError(f"{label} must not be empty")
    unknown = sorted(set(values) - set(choices))
    if unknown:
        raise PresetShapeDataError(
            f"{label} contains unsupported values: {', '.join(unknown)}"
        )
    return values


def _require_string_list(value: object, label: str) -> tuple[str, ...]:
    items = _require_list(value, label)
    values = tuple(
        _require_string(item, f"{label}[{index}]")
        for index, item in enumerate(items)
    )
    if len(values) != len(set(values)):
        raise PresetShapeDataError(f"{label} contains duplicate values")
    return values


def _merge_strings(first: object, second: object) -> tuple[str, ...]:
    merged: list[str] = []
    for values in (first, second):
        assert isinstance(values, tuple)
        for value in values:
            if value not in merged:
                merged.append(value)
    return tuple(merged)


def _expand_cjk_token(
    token: str,
) -> list[tuple[tuple[tuple[str, bool], ...], ...]]:
    """Expand a contiguous CJK query token into alias clauses, preserving unknowns."""
    if token in _SEARCH_ALIASES:
        return [tuple(tuple((w, True) for w in alt) for alt in _SEARCH_ALIASES[token])]
    clauses: list[tuple[tuple[tuple[str, bool], ...], ...]] = []
    pos = 0
    unknown_start: int | None = None
    while pos < len(token):
        matched_key = None
        for key in _CJK_ALIAS_KEYS:
            if token.startswith(key, pos):
                matched_key = key
                break
        if matched_key is not None:
            if unknown_start is not None:
                clauses.append((((token[unknown_start:pos], True),),))
                unknown_start = None
            clauses.append(
                tuple(tuple((w, True) for w in alt) for alt in _SEARCH_ALIASES[matched_key])
            )
            pos += len(matched_key)
        else:
            if unknown_start is None:
                unknown_start = pos
            pos += 1
    if unknown_start is not None:
        clauses.append((((token[unknown_start:], True),),))
    return clauses


def _query_clauses(
    query: str,
) -> tuple[tuple[tuple[tuple[str, bool], ...], ...], ...]:
    """Build AND-of-OR token clauses with (token, exact_word) flags.

    Non-empty queries never degrade to match-all.
    """
    stripped = unicodedata.normalize("NFKC", query).strip()
    if not stripped:
        return ()
    normalized = _CAMEL_BOUNDARY_RE.sub(" ", stripped).casefold()
    raw_tokens = _QUERY_TOKEN_RE.findall(normalized)
    if not raw_tokens:
        return ((((stripped.casefold(), True),),),)
    filtered = [tok for tok in raw_tokens if tok not in _QUERY_STOP_WORDS]
    if not filtered:
        filtered = raw_tokens
    clauses: list[tuple[tuple[tuple[str, bool], ...], ...]] = []
    for token in filtered:
        if _CJK_CHAR_RE.search(token):
            clauses.extend(_expand_cjk_token(token))
        elif token in _SEARCH_ALIASES:
            alias_alts = tuple(
                tuple((w, True) for w in alt) for alt in _SEARCH_ALIASES[token]
            )
            clauses.append((((token, False),), *alias_alts))
        else:
            clauses.append((((token, False),),))
    return tuple(clauses)


def _search_words(value: object) -> frozenset[str]:
    words: set[str] = set()

    def collect(item: object) -> None:
        if isinstance(item, str):
            text = _CAMEL_BOUNDARY_RE.sub(" ", item).casefold()
            words.update(_QUERY_TOKEN_RE.findall(text))
        elif isinstance(item, (list, tuple)):
            for child in item:
                collect(child)
        elif isinstance(item, dict):
            for child in item.values():
                collect(child)

    collect(value)
    return frozenset(words)


def _token_matches_words(token: str, exact: bool, words: frozenset[str]) -> bool:
    if token in words:
        return True
    if exact:
        return False
    return any(word.startswith(token) for word in words)


def _matches_words(
    words: frozenset[str],
    clauses: Sequence[tuple[tuple[tuple[str, bool], ...], ...]],
) -> bool:
    if not clauses:
        return True
    return all(
        any(
            all(_token_matches_words(tok, exact, words) for tok, exact in alt)
            for alt in clause
        )
        for clause in clauses
    )
