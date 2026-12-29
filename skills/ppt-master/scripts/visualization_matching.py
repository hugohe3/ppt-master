#!/usr/bin/env python3
"""
PPT Master - Visualization Intent Matching

Score bilingual evidence for entries supplied by the live visualization catalog.

Usage:
    Import score_candidate and match_confidence in visualization_recall.py.

Examples:
    score_candidate(entry.key, entry.summary, ["quarterly", "trend"])

Dependencies:
    Standard library and recall_matching.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from recall_matching import contains_phrase, normalize_tag


class _Intent(NamedTuple):
    names: str
    signals: str


# Strong structural names and weaker business cues. The catalog supplies the
# canonical English names, membership, selection rules and implementation.
_INTENTS = {
    "line_chart": _Intent(
        "trend|time series|monthly revenue|折线|趋势|走势|时间序列|月度营收",
        "weekly|monthly|quarterly|revenue|growth|over time|月度|季度|营收|增长|同比|环比"),
    "area_chart": _Intent(
        "面积图|面积趋势|累计|累积|cumulative|cumulative trend", "volume|总量"),
    "stacked_area_chart": _Intent(
        "堆叠面积|堆积面积|分层面积", "composition over time|changing mix|构成变化"),
    "dual_axis_line_chart": _Intent(
        "dual axis|dual axes|secondary axis|two axes|combo|combination chart|different units|"
        "different scales|双轴|双轴折线|双轴折线图|双坐标|组合图|柱线|不同单位|不同量纲",
        "cost|shipments|bar|line|成本|出货量"),
    "stock_chart": _Intent(
        "ohlc|candlestick|k 线|股票图", "share price|closing price|股价|开盘|收盘"),
    "waterfall_chart": _Intent(
        "bridge chart|瀑布图|桥形图", "running total|profit bridge|contributions|增减|变动归因"),
    "column_chart": _Intent(
        "vertical bar|柱状|柱形|直柱", "category comparison|sales|revenue|销量|销售额|类别对比"),
    "horizontal_bar_chart": _Intent(
        "bar|条形图|横条|水平柱", "rank|ranking|long labels|排名|排行|长标签"),
    "grouped_bar_chart": _Intent(
        "clustered|grouped column|clustered column|clustered bar|multi series|分组柱状|分组柱形|簇状|多系列对比",
        "side by side|yoy|qoq|column|sales|多系列|并列|销量|同比|环比"),
    "stacked_bar_chart": _Intent(
        "stacked column|堆叠柱|堆积柱|堆叠条形|堆积条形", "category mix|分项构成"),
    "butterfly_chart": _Intent(
        "population pyramid|age pyramid|蝴蝶图|人口金字塔", "mirrored|income vs expense|镜像|收支对比"),
    "dumbbell_chart": _Intent(
        "before vs after|before and after|哑铃图|前后对比", "two state|paired difference|差距|变化幅度"),
    "pareto_chart": _Intent(
        "80 20|帕累托|柏拉图|二八法则", "cumulative share|descending bar|累计占比|贡献度"),
    "bullet_chart": _Intent(
        "target vs actual|actual vs target|子弹图|靶心图", "target|actual|目标值|实际值|达标"),
    "progress_bar_chart": _Intent(
        "进度条", "completion|percent complete|完成率|完成度|进度"),
    "gauge_chart": _Intent(
        "speedometer|仪表盘|仪表图", "threshold|single metric|阈值|单一指标"),
    "histogram_chart": _Intent(
        "frequency distribution|直方图|频数分布", "bins|numeric distribution|分箱|频率分布|分布"),
    "box_plot_chart": _Intent(
        "boxplot|box and whisker|箱线|箱形|盒须", "median|quartiles|outliers|中位数|四分位|异常值"),
    "scatter_chart": _Intent(
        "scatterplot|散点|散布图", "correlation|outlier|关联性|相关性|离群点"),
    "bubble_chart": _Intent(
        "气泡图|泡泡图", "third dimension|bubble size|三维关系|气泡大小"),
    "heatmap_chart": _Intent(
        "heat map|correlation matrix|热力图|热图|相关矩阵", "intensity|activity grid|密度|强度"),
    "radar_chart": _Intent(
        "spider chart|雷达图|蛛网图", "capability profile|dimensions|能力画像|多维评估"),
    "matrix_2x2": _Intent(
        "2x2|2 2|quadrant|four quadrants|四象限|象限图", "impact effort|priority matrix|优先级矩阵"),
    "pie_chart": _Intent(
        "饼图|饼状|扇形图", "share|proportion|part to whole|composition|占比|份额|构成|比例"),
    "donut_chart": _Intent(
        "doughnut|ring chart|环形图|环状图|圆环图|甜甜圈", "share|center total|占比|中心总量"),
    "pie_of_pie_chart": _Intent(
        "secondary pie|复合饼图|子母饼|双饼图", "small slices|secondary detail|小扇区"),
    "bar_of_pie_chart": _Intent(
        "复合条饼|条饼图|饼条图", "bar detail|long tail|长尾切片"),
    "treemap_chart": _Intent(
        "tree map|矩形树图|树状矩形|树图", "nested rectangles|area proportion|面积占比|层级矩形"),
    "sunburst_chart": _Intent(
        "旭日图|多层环形", "hierarchical composition|concentric rings|层级占比|多层构成"),
    "funnel_chart": _Intent(
        "漏斗|阶段衰减", "conversion|drop off|churn|attrition|转化|流失|逐级递减"),
    "sankey_chart": _Intent(
        "alluvial|桑基", "flow|source to destination|流量|流向|资金流"),
    "gantt_chart": _Intent(
        "timeline|project schedule|甘特|时间线|时间轴|排期|项目进度",
        "duration|milestones|dependencies|工期|里程碑|依赖关系"),
    "word_cloud": _Intent(
        "wordcloud|tag cloud|词云", "keywords|word frequency|词频|关键词"),
    "record_table": _Intent(
        "flat records|detail table|明细表|记录表|台账", "record|records|inventory|fields|清单|明细|字段"),
    "metric_table": _Intent(
        "scorecard|kpi|指标表|评分表|成绩单|记分卡",
        "financial|metric|performance|status|revenue|财务|指标|绩效|营收"),
    "comparison_matrix": _Intent(
        "pricing|price list|plan comparison|价格表|定价|套餐|版本对比|对比表",
        "compare|comparison|price|subscription|plan|alternatives|mixed facts|对比|方案|订阅|价格"),
    "feature_matrix": _Intent(
        "feature|feature comparison|feature support|功能矩阵|功能对比|功能表",
        "support|supported|capabilities|功能|支持情况"),
    "rating_matrix": _Intent(
        "harvey balls|ordinal ratings|评分矩阵|评级表", "rating|ratings|ordinal scale|stars|评级|星级|评分"),
    "hierarchical_table": _Intent(
        "financial statement|grouped rows|层级表|分级表|财务报表",
        "hierarchical|subtotals|indented|小计|合计|分组行"),
}

_SKIP_RE = re.compile(r"\bskip\b", re.IGNORECASE)
_ALTERNATIVE_RE = re.compile(r"\([^()]*\)|\b\w+_\w+\b")
_NOISE = set(
    "a an and as at by for from if in into of on or per the to use with "
    "chart charts table tables pick matrix matrices diagram diagrams 图 表 矩阵 图表".split()
)
# Restrict inflection handling to known forms. In particular, keep 'series' intact.
_FORMS = {
    "columns": "column", "bars": "bar", "categories": "category", "values": "value",
    "metrics": "metric", "proportions": "proportion", "shares": "share",
    "trends": "trend", "lines": "line", "costs": "cost", "kpis": "kpi",
    "prices": "price", "plans": "plan", "subscriptions": "subscription",
}


def _phrase(text: str) -> str:
    return " ".join(_FORMS.get(word, word) for word in normalize_tag(text).split())


def score_candidate(key: str, summary: str, tags: list[str]) -> tuple[int, list[str]]:
    """Count only the strongest match per tag. Skip evidence can only subtract."""
    pick, *skip = _SKIP_RE.split(summary, maxsplit=1)
    pick = _phrase(pick)
    pick_words = set(pick.split())
    exclusions = _phrase(_ALTERNATIVE_RE.sub(" ", skip[0])) if skip else ""
    conditions = {part.strip() for part in re.split(r"^(?:if|for) |\bor\b", exclusions)}
    intent = _INTENTS.get(key, _Intent("", ""))
    name = _phrase(key)
    names = {name, name.removesuffix(" chart"), *intent.names.split("|")} - {""}
    signals = set(intent.signals.split("|")) - {""}
    phrases = {tag: _phrase(tag) for tag in tags}
    # Users can supply a compound name as separate, unordered tags. Require
    # every component so "bar" alone never implies "stacked bar".
    components = set()
    for term in names:
        parts = set(term.split())
        if len(parts) > 1 and parts.isdisjoint(_NOISE) and parts.issubset(phrases.values()):
            components.update(parts)

    matched = []
    total = 0
    for tag, phrase in phrases.items():
        words = set(phrase.split()) - _NOISE
        if not words:
            continue
        # Only a whole Skip condition overrides positive cues. For example,
        # "no running total" excludes a waterfall, but "running total" supports it.
        if phrase in conditions and not contains_phrase(pick, phrase):
            total -= 10
            continue
        # A longer structural match (e.g. grouped bar within a sales tag)
        # carries more evidence than an embedded generic mark such as bar.
        length = max((len(term) for term in names if contains_phrase(phrase, term)), default=0)
        if length:
            points = 20 + 10 * length // len(phrase)
        elif phrase in components:
            points = 20
        elif any(contains_phrase(phrase, term) for term in signals):
            points = 10
        elif contains_phrase(pick, phrase):
            points = 5
        elif contains_phrase(exclusions, phrase):
            total -= 10
            continue
        elif words.issubset(pick_words):
            points = 2
        else:
            continue
        total += points
        matched.append(tag)
    return total, matched


def match_confidence(scores: list[int]) -> str:
    """Require a clear lead and at least one strong or several related matches."""
    if not scores:
        return "none"
    best = scores[0]
    lead = best - scores[1] if len(scores) > 1 else best
    if best >= 30 and lead >= 10:
        return "high"
    if best >= 15 and lead >= 5:
        return "medium"
    return "low"
