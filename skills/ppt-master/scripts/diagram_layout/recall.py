#!/usr/bin/env python3
"""
PPT Master - Diagram Candidate Recall

Rank diagram structures and item styles offline. See docs/diagram-fragment.md.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py recall --tag "milestones" --tag "timeline"

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from typing import NamedTuple

from recall_matching import contains_phrase, normalize_tag

from .capabilities import INPUTS, VARIANTS, capability


class _Intent(NamedTuple):
    summary: str
    aliases: str
    styles: tuple[str, ...] = ("card",)


_LOOP_ALIASES = "loop|cyclic|lifecycle|feedback|flywheel|循环|闭环|周期|飞轮"
_ARC_PREFERENCE = {"circle-arrows": 2, "segmented-ring": 1}

# Keys mirror the input contract. An empty variant means the caller omits it.
_INTENTS = {
    ("sequence", "standard"): _Intent(
        "Connect ordered steps along a row, column or switchback.",
        "workflow|process|steps|step by step|switchback|interlock|步骤|顺序|流程|折返|衔接",
        ("chevron", "homePlate", "ribbon-step", "indexed-card")),
    ("sequence", "roadmap"): _Intent(
        "Alternate milestones across a horizontal or vertical timeline.",
        "timeline|milestone|milestones|road map|时间线|时间轴|里程碑|路线图"),
    ("sequence", "ascending-steps"): _Intent(
        "Show successive stages on pillars of increasing height.",
        "rising steps|maturity|progression|进阶|递进|成熟度|上升台阶"),
    ("sequence", "zigzag-diamonds"): _Intent(
        "Alternate diamond markers above and below a path.",
        "diamonds|diamond steps|菱形|折线步骤"),
    ("sequence", "winding-road"): _Intent(
        "Mark stops along a winding vertical road.",
        "road|journey|route|公路|弯道|旅程|蜿蜒"),
    ("sequence", "funnel"): _Intent(
        "Trace conversion through narrowing stages with optional metric labels.",
        "conversion|pipeline|attrition|漏斗|转化|流失"),
    ("sequence", "color-snake"): _Intent(
        "Follow a colored ribbon through a U-turn.",
        "snake|serpentine|蛇形|彩带|回形", ("card", "indexed-card")),
    ("sequence", "stairs-front"): _Intent(
        "Place successive steps on a front-facing staircase.",
        "stairs|staircase|ladder|阶梯|台阶|楼梯", ("card", "indexed-card")),
    ("sequence", "waterfall"): _Intent(
        "Connect descending cards with elbows.",
        "cascade|descending|瀑布|级联|逐级下降", ("card", "ribbon-step")),
    ("sequence", "zigzag-vertical"): _Intent(
        "Alternate callouts on a vertical spine.",
        "vertical zigzag|alternating|纵向折线|左右交替", ("card", "indexed-card")),
    ("sequence", "interaction"): _Intent(
        "Trace messages exchanged between actors over time.",
        "sequence diagram|lifeline|messages|exchange|交互|时序图|消息|通信", ()),
    ("sequence", "filter-mesh"): _Intent(
        "Route inputs through filters to selected outputs.",
        "filter|filtering|screening|筛选|过滤|筛网", ()),
    ("sequence", "ribbon-overlap"): _Intent(
        "Layer overlapping ribbon panels in reading order.",
        "overlapping ribbons|parallelograms|叠带|缎带|平行四边形"),
    ("sequence", "cylinders-3d"): _Intent(
        "Mark stages on rising cylinders.",
        "cylinder|cylinders|cans|圆柱|圆筒"),
    ("sequence", "ascending-stairs-3d"): _Intent(
        "Climb a staircase of three-dimensional blocks.",
        "3d stairs|cubes|立体阶梯|立方体|3d 阶梯"),
    ("sequence", "zigzag-pucks-3d"): _Intent(
        "Connect alternating discs with a dashed path.",
        "pucks|discs|圆盘|圆饼|交错圆盘"),
    ("sequence", "mountain"): _Intent(
        "Mark stages along layered peaks.",
        "peaks|summit|山峰|山脉|登顶"),
    ("hierarchy", "standard"): _Intent(
        "Trace parent-child links and merges across levels.",
        "tree|org chart|organization chart|reporting lines|层级|树形|组织结构|组织架构|上下级",
        ("capsule", "badge-card", "underline")),
    ("hierarchy", "mindmap"): _Intent(
        "Branch from one central idea to either side.",
        "mind map|brainstorm|思维导图|脑图|头脑风暴", ("badge-card", "underline")),
    ("hierarchy", "architecture"): _Intent(
        "Group modules into named layers.",
        "layers|layered|stack|modules|分层|架构|模块", ("card", "minimal-line")),
    ("swimlane", ""): _Intent(
        "Trace handoffs across teams or roles in parallel lanes.",
        "swim lane|swimlanes|handoff|handoffs|cross functional|泳道|跨部门|交接|分工",
        ()),
    ("relation", "network"): _Intent(
        "Link peers in a ring, around a hub or in a force layout.",
        "graph|connections|ecosystem|force|网络|关系网|关系图|生态圈", ("pill", "badge-card")),
    ("relation", "dagre-flow"): _Intent(
        "Route an acyclic flow with branches, decisions and merges.",
        "dagre|dag|flowchart|flow chart|branch|branches|branching|decision|流程图|分支|决策|有向无环",
        ("card", "pill")),
    ("wordcloud", ""): _Intent(
        "Size editable words by their weights.",
        "word cloud|keywords|tag cloud|词云|关键词|词频", ()),
    ("cycle", "ring"): _Intent(
        "Connect the final stage back to the first.",
        f"{_LOOP_ALIASES}|环形", ("pill", "badge-card")),
    ("cycle", "radial"): _Intent(
        "Connect peers to a central hub with spokes.",
        "hub|spokes|hub and spoke|放射|辐射|中心发散", ("icon-medallion", "pill")),
    ("cycle", "segmented-ring"): _Intent(
        "Label sectors of a ring around a shared center.",
        f"{_LOOP_ALIASES}|segments|sectors|分段环|分环|环形分区"),
    ("cycle", "circle-arrows"): _Intent(
        "Show direction with arrows between circular segments.",
        f"{_LOOP_ALIASES}|circular arrows|循环箭头|环形箭头", ("indexed-card", "card")),
    ("quadrant", "grid"): _Intent(
        "Arrange four groups on two optional axes.",
        "quadrants|2x2|2 2|matrix|priority matrix|象限|四格|矩阵|优先级矩阵", ()),
    ("quadrant", "quarter-circular"): _Intent(
        "Place four panels around a quartered disc.",
        "four sectors|quarter circle|四分圆|四分之一圆"),
    ("pyramid", ""): _Intent(
        "Stack tiers with a shared slope and an optional apex.",
        "tiers|pyramidal|金字塔|塔形|层级塔"),
    ("compare", "paired-cards"): _Intent(
        "Compare two lists side by side under opposing headers.",
        "comparison|contrast|versus|vs|pros|cons|before and after|优缺点|利弊|对比|比较|前后",
        ("badge-card", "done-list")),
    ("compare", "mirror-bars"): _Intent(
        "Align two lists of inward-facing pointed bars.",
        "mirror|mirrored|镜像|对称条", ("homePlate",)),
    ("compare", "opposing-arrows"): _Intent(
        "Contrast two positions under opposing arrow headers.",
        "opposition|debate|对向箭头|对立|正反方"),
    ("compare", "venn"): _Intent(
        "Show what two sets share in their overlapping circles.",
        "intersection|overlap|sets|韦恩|维恩|交集|重叠"),
    ("compare", "hierarchy-left-right"): _Intent(
        "Branch outward from two competing positions.",
        "branched comparison|左右分支|分支对比", ("badge-card", "indexed-card")),
    ("grid", ""): _Intent(
        "Arrange peer cards, progress indicators or checklist items in rows.",
        "cards|peers|progress|checklist|check list|done list|tasks|网格|并列|进度|清单|待办",
        ("card", "progress-card", "circular-progress", "done-list")),
    ("columns", "banner-columns"): _Intent(
        "Group lists under parallel banners, including four-column SWOT boards.",
        "swot|four columns|column|banners|四列|多列|分栏|横幅", ("card", "done-list")),
    ("columns", "pillar-cards"): _Intent(
        "Arrange groups as pillars with floating medallions.",
        "pillars|pillar|支柱|柱式|支撑", ("card", "candy-card")),
}

_STYLE_ALIASES = {
    "card": "卡片",
    "top-rule": "top stripe|顶边|顶条",
    "left-accent": "left stripe|左侧条",
    "pill": "药丸",
    "chevron": "interlock|燕尾|箭块",
    "homePlate": "home plate|五边形",
    "minimal-line": "hairline|细线|极简",
    "badge-card": "badge|徽章",
    "icon-medallion": "medallion|图标圆章",
    "ribbon-step": "step badge|步骤带",
    "capsule": "胶囊",
    "underline": "下划线",
    "circular-progress": "progress ring|环形进度|环形进度条|进度环",
    "progress-card": "progress|progress bar|进度|进度条",
    "indexed-card": "numbered|index|序号|编号",
    "done-list": "checklist|check list|tasks|清单|待办|勾选",
    "candy-card": "candy|糖果",
}


def _score(tags, terms, *, exact_only=False):
    """Count each tag once. Favor exact phrases and keep Latin word boundaries."""
    score = 0
    for tag in tags:
        if tag in terms:
            score += 3
        elif not exact_only and any(contains_phrase(tag, term) for term in terms):
            score += 1
    return score


def recall(tags: list[str], limit: int = 5) -> dict:
    """Return matching structures, breaking equal scores in schema order."""
    tags = list(dict.fromkeys(normalize_tag(tag) for tag in tags))
    if not tags or "" in tags:
        raise ValueError("Supply nonempty --tag values")
    if limit < 1:
        raise ValueError("--limit must be positive")

    # A compound style name such as progress-card does not request plain cards.
    style_scores = {
        style: _score(tags, [normalize_tag(style), *aliases.split("|")], exact_only=style == "card")
        for style, aliases in _STYLE_ALIASES.items()
    }
    ranked = []
    for kind in INPUTS:
        kind_score = _score(tags, [kind])
        for variant in VARIANTS.get(kind, ("",)):
            intent = _INTENTS[kind, variant]
            terms = intent.aliases.split("|")
            if variant:
                terms.append(normalize_tag(f"{kind} {variant}"))
                if variant not in INPUTS:
                    terms.append(normalize_tag(variant))
            supported = capability(kind, variant).styles
            explicit_styles = [style for style in supported if style_scores.get(style, 0) > 0]
            if explicit_styles:
                styles = sorted(
                    explicit_styles,
                    key=lambda s: (-style_scores[s], 0 if s in intent.styles else 1),
                )
                style_bonus = style_scores[styles[0]]
            else:
                styles = list(intent.styles)
                style_bonus = 0
            # A structural match takes precedence over a compatible item style.
            structure = kind_score + _score(tags, terms)
            score = 4 * structure + style_bonus
            # Favor native blockArc loops without outweighing an explicit variant.
            if kind == "cycle" and structure:
                score += _ARC_PREFERENCE.get(variant, 0)
            if score:
                ranked.append((score, dict(
                    kind=kind, variant=variant or None, summary=intent.summary,
                    recommended_item_styles=styles,
                    describe_cmd=f"diagram_fragment_svg.py describe {kind}",
                )))
    ranked.sort(key=lambda pair: -pair[0])
    return {"matches": [match for _, match in ranked[:limit]]}
