"""ChartEx native chart XML emitters."""

from __future__ import annotations

from typing import Any

from ..drawingml.theme_colors import _mix, _readable_ink
from ..drawingml.utils import _xml_escape
from .chart_style import (
    _chart_area_sp_pr_xml,
    _chart_colors,
    _chart_text_sizes,
    _classic_chart_style,
    _font_face_xml,
    _solid_fill_xml,
)
from .marker_common import (
    CHARTEX_URI,
    CHART_COLOR_STYLE_REL_TYPE,
    CHART_STYLE_REL_TYPE,
    PACKAGE_REL_TYPE,
    _compact_key,
    _excel_col,
    _relative_luminance,
)


def _chart_ex_legend_xml(payload: dict[str, Any]) -> str:
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    show_legend = payload.get("show_legend", style.get("show_legend", False))
    if not show_legend:
        return ""
    position_key = _compact_key(payload.get("legend_position") or style.get("legend_position") or "bottom")
    positions = {
        "bottom": "b",
        "b": "b",
        "left": "l",
        "l": "l",
        "right": "r",
        "r": "r",
        "top": "t",
        "t": "t",
    }
    position = positions.get(position_key, "b")
    return f'<cx:legend pos="{position}" align="ctr" overlay="0"/>'


def _cx_points(values: list[Any]) -> str:
    return "".join(
        f'<cx:pt idx="{idx}">{_xml_escape(str(value))}</cx:pt>'
        for idx, value in enumerate(values)
    )


def _cx_col_range(start_col: int, col_count: int, row_count: int) -> str:
    start = _excel_col(start_col)
    end = _excel_col(start_col + col_count - 1)
    return f"Sheet1!${start}$2:${end}${row_count + 1}"


def _cx_str_dim(levels: list[list[str]], *, start_col: int, row_count: int) -> str:
    levels_xml = "".join(
        f'<cx:lvl ptCount="{len(level)}">{_cx_points(level)}</cx:lvl>'
        for level in reversed(levels)
    )
    return (
        '<cx:strDim type="cat">'
        f"<cx:f>{_cx_col_range(start_col, len(levels), row_count)}</cx:f>"
        f"{levels_xml}"
        "</cx:strDim>"
    )


def _cx_num_dim(
    values: list[int | float],
    *,
    dim_type: str,
    col: int,
) -> str:
    return (
        f'<cx:numDim type="{dim_type}">'
        f"<cx:f>Sheet1!${_excel_col(col)}$2:${_excel_col(col)}${len(values) + 1}</cx:f>"
        f'<cx:lvl ptCount="{len(values)}" formatCode="General">{_cx_points(values)}</cx:lvl>'
        "</cx:numDim>"
    )


def _chart_ex_data_xml(chart_data: dict[str, Any]) -> str:
    chart_type = chart_data["type"]
    if chart_type in {"sunburst", "treemap"}:
        values = chart_data["values"]
        levels = chart_data["levels"]
        return (
            '<cx:data id="0">'
            f'{_cx_str_dim(levels, start_col=1, row_count=len(values))}'
            f'{_cx_num_dim(values, dim_type="size", col=len(levels) + 1)}'
            "</cx:data>"
        )
    if chart_type == "histogram":
        values = chart_data["values"]
        return f'<cx:data id="0">{_cx_num_dim(values, dim_type="val", col=1)}</cx:data>'
    if chart_type in {"funnel", "pareto", "waterfall"}:
        values = chart_data["values"]
        categories = chart_data["categories"]
        return (
            '<cx:data id="0">'
            f'{_cx_str_dim([categories], start_col=1, row_count=len(values))}'
            f'{_cx_num_dim(values, dim_type="val", col=2)}'
            "</cx:data>"
        )
    if chart_type == "box_whisker":
        parts: list[str] = []
        for idx, item in enumerate(chart_data["series"]):
            start_col = idx * 2 + 1
            parts.append(
                f'<cx:data id="{idx}">'
                f'{_cx_str_dim([item["categories"]], start_col=start_col, row_count=len(item["values"]))}'
                f'{_cx_num_dim(item["values"], dim_type="val", col=start_col + 1)}'
                "</cx:data>"
            )
        return "".join(parts)
    raise RuntimeError(f"Native PPTX {chart_type} chart is outside current basic chart support")


def _chart_ex_title_text(payload: dict[str, Any]) -> str | None:
    raw_title = payload.get("title")
    if isinstance(raw_title, dict):
        raw_title = raw_title.get("text")
    if raw_title is None:
        return None
    title = str(raw_title).strip()
    return title or None


def _chart_ex_series_name(
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> str:
    return str(
        chart_data.get("series_name")
        or _chart_ex_title_text(payload)
        or payload.get("name")
        or chart_data["type"].replace("_", " ").title()
    )


def _chart_ex_series_xml(
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> str:
    chart_type = chart_data["type"]
    series_name = _xml_escape(_chart_ex_series_name(payload, chart_data))
    if chart_type in {"sunburst", "treemap"}:
        value_col = _excel_col(len(chart_data["levels"]) + 1)
        layout_id = chart_type
        label_pos = "ctr" if chart_type == "sunburst" else "inEnd"
        layout_pr = ""
        if chart_type == "treemap":
            parent_labels = chart_data.get("parent_labels", "overlapping")
            layout_pr = (
                "<cx:layoutPr>"
                f'<cx:parentLabelLayout val="{parent_labels}"/>'
                "</cx:layoutPr>"
            )
        return (
            f'<cx:series layoutId="{layout_id}" uniqueId="{{00000000-0000-4000-8000-000000000001}}">'
            f'<cx:tx><cx:txData><cx:f>Sheet1!${value_col}$1</cx:f><cx:v>{series_name}</cx:v></cx:txData></cx:tx>'
            f'<cx:dataLabels pos="{label_pos}"><cx:visibility seriesName="0" categoryName="1" value="1"/></cx:dataLabels>'
            '<cx:dataId val="0"/>'
            f"{layout_pr}"
            "</cx:series>"
        )
    if chart_type == "histogram":
        return (
            '<cx:series layoutId="clusteredColumn" uniqueId="{00000000-0000-4000-8000-000000000001}">'
            f'<cx:tx><cx:txData><cx:f>Sheet1!$A$1</cx:f><cx:v>{series_name}</cx:v></cx:txData></cx:tx>'
            '<cx:dataId val="0"/><cx:layoutPr><cx:binning intervalClosed="r"/></cx:layoutPr>'
            "</cx:series>"
        )
    if chart_type == "pareto":
        return (
            '<cx:series layoutId="clusteredColumn" uniqueId="{00000000-0000-4000-8000-000000000001}">'
            f'<cx:tx><cx:txData><cx:f>Sheet1!$B$1</cx:f><cx:v>{series_name}</cx:v></cx:txData></cx:tx>'
            '<cx:dataId val="0"/><cx:layoutPr><cx:aggregation/></cx:layoutPr>'
            '<cx:axisId val="1"/></cx:series>'
            '<cx:series layoutId="paretoLine" ownerIdx="0" uniqueId="{00000000-0000-4000-8000-000000000002}">'
            '<cx:axisId val="2"/></cx:series>'
        )
    if chart_type == "waterfall":
        subtotals_xml = ""
        if chart_data.get("subtotals"):
            subtotal_items = "".join(f'<cx:idx val="{idx}"/>' for idx in chart_data["subtotals"])
            subtotals_xml = f"<cx:subtotals>{subtotal_items}</cx:subtotals>"
        return (
            '<cx:series layoutId="waterfall" uniqueId="{00000000-0000-4000-8000-000000000001}">'
            f'<cx:tx><cx:txData><cx:f>Sheet1!$B$1</cx:f><cx:v>{series_name}</cx:v></cx:txData></cx:tx>'
            '<cx:dataLabels pos="outEnd"><cx:visibility seriesName="0" categoryName="0" value="1"/></cx:dataLabels>'
            f'<cx:dataId val="0"/><cx:layoutPr>{subtotals_xml}</cx:layoutPr>'
            "</cx:series>"
        )
    if chart_type == "funnel":
        return (
            '<cx:series layoutId="funnel" uniqueId="{00000000-0000-4000-8000-000000000001}">'
            f'<cx:tx><cx:txData><cx:f>Sheet1!$B$1</cx:f><cx:v>{series_name}</cx:v></cx:txData></cx:tx>'
            '<cx:dataLabels><cx:visibility seriesName="0" categoryName="0" value="1"/></cx:dataLabels>'
            '<cx:dataId val="0"/></cx:series>'
        )
    if chart_type == "box_whisker":
        parts: list[str] = []
        for idx, item in enumerate(chart_data["series"]):
            value_col = _excel_col(idx * 2 + 2)
            parts.append(
                f'<cx:series layoutId="boxWhisker" uniqueId="{{00000000-0000-4000-8000-{idx + 1:012d}}}">'
                f'<cx:tx><cx:txData><cx:f>Sheet1!${value_col}$1</cx:f><cx:v>{_xml_escape(str(item["name"]))}</cx:v></cx:txData></cx:tx>'
                f'<cx:dataId val="{idx}"/><cx:layoutPr>'
                '<cx:visibility meanMarker="1" outliers="1"/>'
                '<cx:statistics quartileMethod="exclusive"/>'
                '</cx:layoutPr></cx:series>'
            )
        return "".join(parts)
    raise RuntimeError(f"Native PPTX {chart_type} chart is outside current basic chart support")


def _chart_ex_axes_xml(chart_data: dict[str, Any]) -> str:
    chart_type = chart_data["type"]
    if chart_type in {"sunburst", "treemap"}:
        return ""
    if chart_type == "pareto":
        return (
            '<cx:axis id="0"><cx:catScaling gapWidth="0"/><cx:tickLabels/></cx:axis>'
            '<cx:axis id="1"><cx:valScaling/><cx:majorGridlines/><cx:tickLabels/></cx:axis>'
            '<cx:axis id="2"><cx:valScaling max="1" min="0"/><cx:units unit="percentage"/><cx:tickLabels/></cx:axis>'
        )
    if chart_type == "funnel":
        return '<cx:axis id="1"><cx:catScaling gapWidth="0.06"/><cx:tickLabels/></cx:axis>'
    if chart_type == "waterfall":
        value = chart_data.get("axes", {}).get("value", {})
        labels = value.get("visible", value.get("label_position") == "next_to")
        labels = labels and value.get("label_position") != "none"
        grid = value.get("major_gridlines", False)
        hidden = ' hidden="1"' if not (grid or labels) else ""
        scaling = "".join(
            f' {attr}="{value[key]}"'
            for key, attr in (("minimum", "min"), ("maximum", "max"), ("major_unit", "majorUnit"))
            if key in value
        )
        # A grid without labels needs a live scale, but no visible axis line.
        line = '<cx:spPr><a:ln><a:noFill/></a:ln></cx:spPr>' if grid and not labels else ""
        return (
            '<cx:axis id="0"><cx:catScaling gapWidth="0.5"/><cx:tickLabels/></cx:axis>'
            f'<cx:axis id="1"{hidden}><cx:valScaling{scaling}/>'
            f'{"<cx:majorGridlines/>" if grid else ""}{"<cx:tickLabels/>" if labels else ""}'
            f'{line}</cx:axis>'
        )
    gap_width = "1" if chart_type == "box_whisker" else "0"
    return (
        f'<cx:axis id="0"><cx:catScaling gapWidth="{gap_width}"/><cx:tickLabels/></cx:axis>'
        '<cx:axis id="1"><cx:valScaling/><cx:majorGridlines/><cx:tickLabels/></cx:axis>'
    )


def _chart_ex_xml(
    payload: dict[str, Any],
    chart_data: dict[str, Any],
    *,
    chart_rels_id: str,
    chart_style: dict[str, str | None] | None = None,
    companion_title: bool = False,
) -> bytes:
    if chart_style is None:
        chart_style = _classic_chart_style(payload, None)
    data_xml = _chart_ex_data_xml(chart_data)
    series_xml = _chart_ex_series_xml(payload, chart_data)
    axes_xml = _chart_ex_axes_xml(chart_data)
    title = None if companion_title else _chart_ex_title_text(payload)
    title_xml = (
        '<cx:title pos="t" align="ctr" overlay="0">'
        f'<cx:tx><cx:txData><cx:v>{_xml_escape(title)}</cx:v>'
        '</cx:txData></cx:tx></cx:title>'
        if title is not None else ""
    )
    xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cx:chartSpace xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
               xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
               xmlns:cx="{CHARTEX_URI}">
<cx:chartData><cx:externalData r:id="{chart_rels_id}" cx:autoUpdate="0"/>{data_xml}</cx:chartData>
<cx:chart>{title_xml}
<cx:plotArea><cx:plotAreaRegion>{series_xml}</cx:plotAreaRegion>{axes_xml}</cx:plotArea>
{_chart_ex_legend_xml(payload)}</cx:chart>
{_chart_area_sp_pr_xml(chart_style.get("chart_fill"), "cx")}
</cx:chartSpace>'''
    return xml.encode("utf-8")


def _chart_ex_rels_xml(workbook_target: str, style_target: str, colors_target: str) -> bytes:
    xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="{PACKAGE_REL_TYPE}" Target="{_xml_escape(workbook_target)}"/>
<Relationship Id="rId2" Type="{CHART_STYLE_REL_TYPE}" Target="{_xml_escape(style_target)}"/>
<Relationship Id="rId3" Type="{CHART_COLOR_STYLE_REL_TYPE}" Target="{_xml_escape(colors_target)}"/>
</Relationships>'''
    return xml.encode("utf-8")


def _chart_ex_style_xml(
    chart_type: str,
    chart_style: dict[str, str | None],
    text_sizes: dict[str, int] | None = None,
) -> bytes:
    """Resolve ChartEx style entries in schema order against the authored surface."""
    sizes = text_sizes or _chart_text_sizes(chart_style)
    face = _font_face_xml(chart_style.get("font_face"))
    fill = chart_style.get("chart_fill")
    text = chart_style.get("text_color") or "404040"
    if fill:
        text = _readable_ink(fill, [text])
    surface = fill or ("000000" if _relative_luminance(text) > 0.5 else "FFFFFF")
    grid = chart_style.get("grid_color", _mix(surface, text, 0.2))
    axis = chart_style.get("axis_color", grid)
    connector = chart_style.get("series_line_color", _mix(grid or surface, text, 0.22))
    ink = f'<a:srgbClr val="{text}"/>'
    inside = '<a:schemeClr val="lt1"/>'
    label = ink if chart_type == "waterfall" else inside
    auto = '<cs:styleClr val="auto"/>'
    point = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    edge = "<a:noFill/>" if chart_type == "waterfall" else f"<a:solidFill>{inside}</a:solidFill>"
    parts = [
        '<cs:chartStyle xmlns:cs="http://schemas.microsoft.com/office/drawing/2012/chartStyle" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" id="410">'
    ]

    def line(color: str | None, width: int = 9525) -> str:
        return f'<a:ln w="{width}">{_solid_fill_xml(color)}<a:round/></a:ln>'

    def entry(
        name: str, shape: str = "", size: str = "", *, color: str = ink,
        auto_fill: bool = False, auto_line: bool = False, body: str = "",
    ) -> None:
        mods = ' mods="allowNoFillOverride allowNoLineOverride"' if name.endswith(("Area", "Area3D")) else ""
        parts.append(
            f'<cs:{name}{mods}><cs:lnRef idx="0">{auto if auto_line else ""}</cs:lnRef>'
            f'<cs:fillRef idx="0">{auto if auto_fill else ""}</cs:fillRef><cs:effectRef idx="0"/>'
            f'<cs:fontRef idx="minor">{color}</cs:fontRef>'
        )
        if shape:
            parts.append(f"<cs:spPr>{shape}</cs:spPr>")
        if size:
            parts.append(f'<cs:defRPr sz="{sizes[size]}">{face}</cs:defRPr>')
        parts.append(f"{body}</cs:{name}>")

    entry("axisTitle", size="axis_title")
    entry("categoryAxis", line(axis), "axis")
    entry("chartArea", _solid_fill_xml(fill) + "<a:ln><a:noFill/></a:ln>", "base")
    entry("dataLabel", size="base", color=label)
    entry(
        "dataLabelCallout", _solid_fill_xml(surface) + line(grid), "base",
        body=('<cs:bodyPr rot="0" spcFirstLastPara="1" vertOverflow="clip" horzOverflow="clip" '
              'vert="horz" wrap="square" lIns="36576" tIns="18288" rIns="36576" bIns="18288" '
              'anchor="ctr" anchorCtr="1"><a:spAutoFit/></cs:bodyPr>'),
    )
    entry("dataPoint", point + f'<a:ln w="19050">{edge}</a:ln>', auto_fill=True)
    entry("dataPoint3D", point, auto_fill=True)
    stroke = f'<a:ln w="28575" cap="rnd">{point}<a:round/></a:ln>'
    entry("dataPointLine", stroke, auto_line=True)
    entry("dataPointMarker", point + f'<a:ln w="9525">{edge}</a:ln>', auto_fill=True)
    parts.append('<cs:dataPointMarkerLayout symbol="circle" size="5"/>')
    entry("dataPointWireframe", stroke, auto_line=True)
    entry("dataTable", line(grid), "base")
    entry("downBar", _solid_fill_xml(text) + line(axis))
    entry("dropLine", line(connector))
    entry("errorBar", line(axis))
    entry("floor")
    entry("gridlineMajor", line(grid, 6350))
    entry("gridlineMinor", line(grid, 3175))
    entry("hiLoLine", line(axis))
    entry("leaderLine", line(connector))
    entry("legend", size="legend")
    entry("plotArea")
    entry("plotArea3D")
    entry("seriesAxis", line(axis), "axis")
    entry("seriesLine", line(connector))
    entry("title", size="title")
    entry("trendline", f'<a:ln w="19050" cap="rnd">{point}<a:prstDash val="sysDash"/></a:ln>', auto_line=True)
    entry("trendlineLabel", size="base")
    entry("upBar", _solid_fill_xml(surface) + line(axis))
    entry("valueAxis", line(axis), "axis")
    entry("wall")
    parts.append("</cs:chartStyle>")
    return "".join(parts).encode("utf-8")


def _chart_ex_colors_xml(payload: dict[str, Any]) -> bytes:
    """Return a ChartEx color style that consumes the marker palette when present."""
    colors = _chart_colors(payload)
    if not colors:
        return b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cs:colorStyle xmlns:cs="http://schemas.microsoft.com/office/drawing/2012/chartStyle"
               xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
               meth="cycle" id="10">
<a:schemeClr val="accent1"/><a:schemeClr val="accent2"/><a:schemeClr val="accent3"/>
<a:schemeClr val="accent4"/><a:schemeClr val="accent5"/><a:schemeClr val="accent6"/>
</cs:colorStyle>'''
    color_entries = "".join(
        f'<a:srgbClr val="{color}"/>'
        for color in colors
    )
    xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cs:colorStyle xmlns:cs="http://schemas.microsoft.com/office/drawing/2012/chartStyle"
               xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
               meth="cycle" id="10">
{color_entries}
</cs:colorStyle>'''
    return xml.encode("utf-8")
