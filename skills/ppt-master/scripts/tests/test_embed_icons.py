#!/usr/bin/env python3
"""Regression tests for icon attributes, geometry and native export."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

try:
    import pathops
except ImportError:
    pathops = None


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
ICONS_DIR = SCRIPTS_DIR.parent / 'templates' / 'icons'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import finalize_svg  # noqa: E402
from pptx_to_svg.preset_authoring import render_preset_shape_fragment  # noqa: E402
from svg_finalize.embed_icons import (  # noqa: E402
    extract_paths_from_icon,
    generate_icon_group,
    parse_use_element,
    process_svg_file,
    resolve_icon_color,
)
from svg_to_pptx import shape_boolean  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.drawingml.converter import SvgNativeConversionError, convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.utils import EMU_PER_PX  # noqa: E402
from svg_xml import SVG_NS  # noqa: E402


def _export_icon(name: str) -> ET.Element:
    """Export one bundled icon at its native viewBox size."""
    with tempfile.TemporaryDirectory() as temporary:
        project = Path(temporary)
        icon = project / 'icons' / f'{name}.svg'
        icon.parent.mkdir(parents=True)
        icon.write_bytes((ICONS_DIR / f'{name}.svg').read_bytes())
        slide = project / '01.svg'
        slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            f'<use data-icon="{name}" fill="#1A73E8"/></svg>',
            encoding='utf-8',
        )
        xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=project)
        return ET.fromstring(xml)


class IconAttributeSecurityTests(unittest.TestCase):
    def test_rejects_single_quoted_transform_injection_before_write(self) -> None:
        source = (
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<use data-icon="chunk-filled/rocket" '
            'transform=\'translate(10, 10)" ONMOUSEOVER="alert(1)\'/></svg>'
        )
        with self.assertRaisesRegex(ValueError, 'Invalid icon transform'):
            parse_use_element(source)
        with patch.object(Path, 'exists', return_value=True), \
                patch.object(Path, 'read_bytes', return_value=source.encode()), \
                patch.object(Path, 'write_bytes') as write:
            with self.assertRaisesRegex(ValueError, 'Invalid icon transform'):
                process_svg_file(Path('/unused/svg_output/01.svg'), Path('/unused/icons'))
            write.assert_not_called()

    def test_direct_generation_escapes_attribute_boundaries(self) -> None:
        payload = 'translate(10, 10)" ONMOUSEOVER="alert(1)'
        for style, attribute in (
            ('fill', 'transform'), ('stroke', 'transform'),
            ('preserve', 'transform'), ('stroke', 'stroke-width'),
        ):
            with self.subTest(style=style, attribute=attribute):
                attrs = {'icon': 'chunk-filled/rocket', 'fill': '#000000', attribute: payload}
                output = generate_icon_group(attrs, ['<path d="M0 0h1v1z"/>'], style, (1, 2, 16, 16))
                group = ET.fromstring(output)
                self.assertEqual(group.get(attribute), payload)
                self.assertNotIn('" ONMOUSEOVER=', output)
                self.assertFalse(any(
                    name.lower().startswith('on')
                    for element in group.iter() for name in element.attrib
                ))

    def test_legal_transforms_remain_authoritative(self) -> None:
        for transform in (
            'translate(10, 10)',
            'matrix(1 0 0 1 10 20)',
            'matrix(1, 0, 0, 1, -1e2, .5)',
            'translate(-10, +.5) scale(2) rotate(45, 10, 20) skewX(5) skewY(-5)',
        ):
            with self.subTest(transform=transform):
                attrs = parse_use_element(
                    '<use data-icon="chunk-filled/rocket" x="99" y="88" width="48" '
                    f"transform='{transform}'/>"
                )
                group = ET.fromstring(generate_icon_group(attrs, ['<path d="M0 0h1"/>'], 'fill', 16))
                self.assertEqual(attrs['transform'], transform)
                self.assertEqual(group.get('transform'), transform)

    def test_legal_colors(self) -> None:
        for color in (
            '#abc', '#abcd', '#123ABC', '#123ABC80', 'none', 'currentColor',
            'rebeccapurple', 'rgb(255, 0, 10)', 'rgba(100%, 0%, 20%, .5)',
            'hsl(120, 50%, 40%)', 'hsla(120, 50%, 40%, .5)',
        ):
            with self.subTest(color=color):
                attrs = parse_use_element(f'<use data-icon="chunk-filled/rocket" fill="{color}"/>')
                self.assertEqual(resolve_icon_color(attrs, 'fill'), color)
                group = ET.fromstring(generate_icon_group(attrs, ['<path d="M0 0h1"/>'], 'fill', 16))
                self.assertEqual(group.get('fill'), color)

    def test_outline_colors_and_stroke_width_units(self) -> None:
        for width in ('0', '2', '1.5', '.5px', '0.1em', '10%'):
            with self.subTest(width=width):
                attrs = parse_use_element(
                    '<use data-icon="tabler-outline/home" fill="none" '
                    f'stroke="currentColor" stroke-width="{width}"/>'
                )
                self.assertNotIn('width', attrs)
                group = ET.fromstring(generate_icon_group(attrs, ['<path d="M0 0h1"/>'], 'stroke', 24))
                self.assertEqual(group.get('fill'), 'none')
                self.assertEqual(group.get('stroke'), 'currentColor')
                self.assertEqual(group.get('stroke-width'), width)

    def test_rejects_unsafe_attribute_grammars(self) -> None:
        for attribute, value in (
            ('fill', '#12'), ('fill', '#12345'), ('fill', '#1234567'),
            ('fill', 'url(#gradient)'), ('stroke', 'url(https://example.invalid/x)'),
            ('fill', '#fff" ONMOUSEOVER="alert(1)'),
            ('stroke', '#fff" ONMOUSEOVER="alert(1)'),
            ('fill', 'rgb(1, 2, expression(alert(1)))'),
            ('transform', 'translate(10, 10);alert(1)'),
            ('transform', 'matrix(1 0 0 1 NaN 0)'), ('transform', 'rotate()'),
            ('transform', 'translate(1,,2)'), ('transform', 'translate(1.2.3)'),
            ('stroke-width', '2" ONMOUSEOVER="alert(1)'),
            ('stroke-width', 'calc(1px + 2px)'), ('stroke-width', '2pt'),
        ):
            with self.subTest(attribute=attribute, value=value):
                with self.assertRaisesRegex(ValueError, f'Invalid icon {attribute}'):
                    parse_use_element(f'<use data-icon="chunk-filled/rocket" {attribute}=\'{value}\'/>')

    def test_direct_color_resolution_rejects_unsafe_values(self) -> None:
        for style in ('fill', 'stroke'):
            for attribute in ('fill', 'stroke'):
                with self.subTest(style=style, attribute=attribute):
                    attrs = {attribute: '#fff" ONMOUSEOVER="alert(1)'}
                    with self.assertRaisesRegex(ValueError, f'Invalid icon {attribute}'):
                        resolve_icon_color(attrs, style)
                    with self.assertRaisesRegex(ValueError, f'Invalid icon {attribute}'):
                        generate_icon_group(attrs, ['<path d="M0 0h1"/>'], style, 16)


class IconContractTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.icon = self.project / 'icons' / 'custom' / 'badge.svg'
        self.icon.parent.mkdir(parents=True)
        self.slide = self.project / 'svg_output' / '01.svg'
        self.slide.parent.mkdir()
        self.final = self.project / 'svg_final' / self.slide.name
        self.write_icon('<rect width="100" height="50" fill="#112233"/>')
        self.slide.write_text(self.page('<use data-icon="custom/badge"/>'), encoding='utf-8')

    @staticmethod
    def page(body: str) -> str:
        return f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{body}</svg>'

    @staticmethod
    def badge() -> str:
        return render_preset_shape_fragment(
            'chevron', (0, 0, 100, 50), element_id='tag', style={'fill': '#123456', 'stroke': 'none'},
        )

    def write_icon(self, body: str) -> None:
        self.icon.write_text(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 100 50" data-icon-style="preserve-color">{body}</svg>',
            encoding='utf-8',
        )

    def assert_finalize_refused(self, message: str) -> None:
        self.final.parent.mkdir(exist_ok=True)
        self.final.write_bytes(b'previous')
        error = io.StringIO()
        with redirect_stderr(error):
            self.assertFalse(finalize_svg.finalize_project(self.project, {'embed_icons': True}, quiet=True))
        self.assertIn(message, error.getvalue())
        self.assertEqual(self.final.read_bytes(), b'previous')

    def test_every_consumer_rejects_presets_in_icon_assets(self) -> None:
        hint = 'move native presets onto the slide or use ordinary SVG icon geometry'
        source = self.slide.read_bytes()
        badge = self.badge()
        self.assertIn('75 0', badge)
        for fragment in (
            '<rect data-pptx-preset="chevron" width="100" height="50"/>',
            badge,
            badge.replace('75 0', '82 7'),
            render_preset_shape_fragment(
                'bentConnector3', (0, 0, 100, 50), element_id='link', object_kind='connector',
                style={'fill': 'none', 'stroke': '#123456'},
            ),
        ):
            with self.subTest(fragment=fragment):
                self.write_icon(fragment)
                results = [
                    SVGQualityChecker().check_file(str(self.slide)),
                    SVGQualityChecker()._check_roundtrip_file(
                        self.slide, SimpleNamespace(source_refs={}), ET.fromstring(self.page('')), {}, {},
                        output_index=1, source_slide=1,
                    ),
                ]
                for result in results:
                    self.assertFalse(result['passed'])
                    self.assertTrue(any(
                        str(self.icon) in error and hint in error for error in result['errors']
                    ), result['errors'])
                with self.assertRaisesRegex(SvgNativeConversionError, hint):
                    convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
                with self.assertRaisesRegex(ValueError, hint):
                    process_svg_file(self.slide, self.project / 'icons')
                self.assertEqual(self.slide.read_bytes(), source)
                self.assert_finalize_refused(hint)

    def test_new_authored_presets_are_rejected_even_if_loader_skips_asset_checks(self) -> None:
        badge = self.badge()
        self.slide.write_text(self.page(badge + '<use data-icon="custom/badge"/>'), encoding='utf-8')
        xml, *_ = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
        self.assertIn('prst="chevron"', xml)
        self.assertTrue(finalize_svg.finalize_project(self.project, {'embed_icons': True}, quiet=True))

        def inject_element(root, _icons_dir):
            root[-1] = ET.fromstring(self.page(badge))[0]
            return 1

        def inject_file(candidate, _icons_dir, **kwargs):
            candidate.write_text(self.page(badge + badge), encoding='utf-8')
            return 1

        with patch('svg_to_pptx.use_expander.expand_use_data_icons', inject_element):
            with self.assertRaisesRegex(SvgNativeConversionError, 'move native presets onto the slide'):
                convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
        with patch.object(finalize_svg, 'embed_icons_in_file', inject_file):
            self.assert_finalize_refused('move native presets onto the slide')

    def test_real_paired_and_prefixed_placeholders_preserve_unrelated_bytes(self) -> None:
        prefix = (
            f'\ufeff<s:svg xmlns:s="{SVG_NS}" viewBox="0 0 1280 720">\r\n'
            '<!-- <use data-icon="missing/comment"/> -->\n'
            '<?example <use data-icon="missing/pi"/> ?>\r\n'
            '<s:metadata><![CDATA[<use data-icon="missing/cdata"/>]]>'
            '<m:use xmlns:m="urn:foreign" data-icon="missing/private"/></s:metadata>\n'
        )
        suffix = '\r\n</s:svg>'
        self.slide.write_bytes((
            prefix + f'<use xmlns="{SVG_NS}" id="first" data-icon="custom/badge"></use>'
            '<s:use data-edit-annotation="a > b &amp; c" id="second" data-icon="custom/badge"/>'
            '<s:use data-icon="custom/badge" id="third"> </s:use>' + suffix
        ).encode())
        self.assertTrue(finalize_svg.finalize_project(self.project, {'embed_icons': True}, quiet=True))
        output = self.final.read_bytes()
        self.assertTrue(output.startswith(prefix.encode()))
        self.assertTrue(output.endswith(suffix.encode()))
        groups = ET.fromstring(output).findall(f'{{{SVG_NS}}}g')
        self.assertEqual([group.get('id') for group in groups], ['first', 'second', 'third'])
        self.assertEqual(groups[1].get('data-edit-annotation'), 'a > b & c')
        self.assertTrue(all(group[0].tag == f'{{{SVG_NS}}}rect' for group in groups))

    def test_leftover_icon_blocks_publication_only_when_inlining_enabled(self) -> None:
        self.assertTrue(finalize_svg.finalize_project(self.project, {'embed_icons': False}, quiet=True))
        self.assertEqual(self.slide.read_bytes(), self.final.read_bytes())
        with patch.object(finalize_svg, 'embed_icons_in_file', return_value=0):
            self.assert_finalize_refused('unresolved <use data-icon="custom/badge">')
        self.write_icon('<use data-icon="custom/nested"/>')
        with self.assertRaisesRegex(ValueError, 'unresolved <use data-icon="custom/nested">'):
            process_svg_file(self.slide, self.project / 'icons')
        self.assert_finalize_refused('unresolved <use data-icon="custom/nested">')

    def test_live_preview_ignores_icon_examples_in_comments_and_pis(self) -> None:
        from svg_editor.server import _inline_icons

        examples = '<!-- <use data-icon="custom/badge"/> --><?icon <use data-icon="missing/example"/> ?>'
        source = self.page(examples + '<use data-icon="custom/badge" id="show"></use>')
        preview, warnings = _inline_icons(source, self.project / 'icons', self.slide.parent)
        self.assertEqual(warnings, [])
        self.assertIn(examples, preview)
        self.assertEqual(ET.fromstring(preview)[0].get('id'), 'show')

    def test_instance_ids_preserve_private_icon_metadata_namespace_resets(self) -> None:
        self.write_icon(
            '<metadata><rect xmlns="" data-pptx-preset="private"/>'
            '<g xmlns="urn:custom" data-pptx-authoring="preset"/></metadata>'
            '<rect id="body" width="100" height="50" fill="#123456"/>'
        )
        self.assertEqual(SVGQualityChecker().check_file(str(self.slide))['errors'], [])
        xml, *_ = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
        self.assertIn('prst="rect"', xml)
        self.assertTrue(finalize_svg.finalize_project(self.project, {'embed_icons': True}, quiet=True))
        root = ET.parse(self.final).getroot()
        self.assertEqual(root.find('.//rect').get('data-pptx-preset'), 'private')
        self.assertEqual(root.find('.//{urn:custom}g').get('data-pptx-authoring'), 'preset')
        self.assertEqual(root.find(f'.//{{{SVG_NS}}}rect').get('id'), 'icon-instance-1-body')


class PreserveColorMarkerTests(unittest.TestCase):
    def test_instance_marker_keeps_offset_viewbox_and_respects_single_dimension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            asset = project / 'icons' / 'custom' / 'section.svg'
            asset.parent.mkdir(parents=True)
            asset.write_text(
                '<svg viewBox = "-5, 10, 100, 300"><rect x="-5" y="10" width="100" height="300" '
                'fill="#FFA500" stroke="#334455" stroke-width="3"/></svg>', encoding='utf-8',
            )
            slide = project / '01.svg'
            for dimensions in ('size="600px"', 'width="200"', 'height="600"', 'size="20" width="200" height="600"'):
                with self.subTest(dimensions=dimensions):
                    slide.write_text(
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720"><use data-icon="custom/section" '
                        f'x="30" y="40" {dimensions} data-icon-style="preserve-color"/></svg>', encoding='utf-8',
                    )
                    process_svg_file(slide, project / 'icons')
                    group = ET.parse(slide).getroot()[0]
                    self.assertEqual(group.get('transform'), 'translate(30, 40) scale(2)')
                    self.assertEqual(group[0].get('transform'), 'translate(5, -10)')
                    rect = group[0][0]
                    self.assertEqual(rect.get('fill'), '#FFA500')
                    self.assertEqual(rect.get('stroke'), '#334455')
                    self.assertEqual(rect.get('stroke-width'), '3')

    def test_size_is_positive_and_uses_project_lengths(self) -> None:
        for size in ('0', '-1', 'NaN', '10%', '24pt'):
            with self.subTest(size=size), self.assertRaises(ValueError):
                parse_use_element(f'<use data-icon="custom/section" size="{size}"/>')

    def test_preserved_root_paint_survives_both_expanders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            icon = project / 'icons' / 'brand' / 'mark.svg'
            icon.parent.mkdir(parents=True)
            icon.write_text(
                '<svg viewBox="0 0 24 24" data-icon-style="preserve-color" fill="none" '
                'stroke="#111111" style="stroke:#FF6600;stroke-width:2">'
                '<path d="M1 5L20 6"/><path d="M1 9L20 10" stroke="#3366FF"/></svg>', encoding='utf-8',
            )
            slide = project / '01.svg'
            slide.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                '<use data-icon="brand/mark" width="24" height="24"/></svg>', encoding='utf-8',
            )
            for finalize in (False, True):
                if finalize:
                    process_svg_file(slide, project / 'icons')
                xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=project)
                self.assertIn('val="FF6600"', xml)
                self.assertIn('val="3366FF"', xml)
                self.assertEqual(xml.count('<a:ln w="19050"'), 2)

    def test_single_and_double_quoted_markers_both_preserve_the_asset(self) -> None:
        asset = (
            '<svg viewBox="0 0 48 24" data-icon-style={q}preserve-color{q}>'
            '<g transform="translate(8 0)"><rect width="20" height="20" fill="#ff0000"/>'
            '<text>A</text></g></svg>'
        )
        for quote in ("'", '"'):
            with self.subTest(quote=quote), \
                    patch.object(Path, "exists", return_value=True), \
                    patch.object(Path, "read_text", return_value=asset.format(q=quote)):
                parts, style, _ = extract_paths_from_icon(Path("logo.svg"))
            self.assertEqual(style, "preserve")
            self.assertIn("#ff0000", "".join(parts))
            self.assertIn("<text>", "".join(parts))

    def test_single_quoted_stroke_icon_is_detected_as_stroke(self) -> None:
        icon = "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor'><path d='M4 12h16'/></svg>"
        with patch.object(Path, "exists", return_value=True), \
                patch.object(Path, "read_text", return_value=icon):
            _, style, _ = extract_paths_from_icon(Path("arrow.svg"))
        self.assertEqual(style, "stroke")


class OutlineIconFilledDetailTests(unittest.TestCase):
    def _outline(self, root: str = '', path: str = '', use: str = '') -> Path:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        project = Path(temp.name)
        asset = project / 'icons' / 'outline' / 'corner.svg'
        asset.parent.mkdir(parents=True)
        paint = '' if 'currentColor' in root else 'fill="none" stroke="currentColor"'
        asset.write_text(
            f'<svg viewBox="0 0 24 24" {paint} {root}>'
            f'<path d="M2 10L12 2L22 10" {path}/></svg>', encoding='utf-8',
        )
        slide = project / '01.svg'
        slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            f'<use data-icon="outline/corner" fill="#123456" {use}/></svg>', encoding='utf-8',
        )
        return slide

    def test_root_instance_and_subpath_miter_limits_inherit_with_inline_precedence(self) -> None:
        direct = 'stroke-miterlimit="1.016"'
        inline = 'stroke-miterlimit="2" style="stroke-miterlimit:1.016"'
        for root, path, use in (
            (direct, '', ''), (inline, '', ''), ('', '', direct), ('', '', inline),
            ('style="stroke:currentColor;fill:none;stroke-miterlimit:1.016"', '', ''),
            ('', direct, ''), ('stroke-miterlimit="2"', inline, 'stroke-miterlimit="3"'),
        ):
            with self.subTest(root=root, path=path, use=use):
                slide = self._outline(root, path, use)
                self.assertEqual(SVGQualityChecker().check_file(str(slide))['errors'], [])
                xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=slide.parent)
                self.assertIn('<a:miter lim="101600"/>', xml)
                process_svg_file(slide, slide.parent / 'icons')
                expanded, *_ = convert_svg_to_slide_shapes(slide, resource_root=slide.parent)
                self.assertIn('<a:miter lim="101600"/>', expanded)

    def test_expanded_icon_rejects_invalid_outline_values(self) -> None:
        for where, attr in (
            ('root', 'stroke-miterlimit="0.5"'), ('path', 'stroke-miterlimit="4px"'),
            ('path', 'style="stroke-linejoin:invalid"'), ('use', 'stroke-miterlimit="0"'),
        ):
            with self.subTest(where=where, attr=attr):
                slide = self._outline(**{where: attr})
                prop = 'stroke-linejoin' if 'linejoin' in attr else 'stroke-miterlimit'
                errors = SVGQualityChecker().check_file(str(slide))['errors']
                self.assertTrue(any(prop in error for error in errors), errors)
                with self.assertRaisesRegex(SvgNativeConversionError, prop):
                    convert_svg_to_slide_shapes(slide, resource_root=slide.parent)

    def _group(self, name: str) -> ET.Element:
        elements, style, base_size = extract_paths_from_icon(ICONS_DIR / f'{name}.svg')
        self.assertEqual(style, 'stroke')
        return ET.fromstring(generate_icon_group(
            {'x': 0, 'y': 0, 'width': 48, 'height': 48, 'fill': '#1A73E8', 'icon': name},
            elements, style, base_size,
        ))

    def test_filled_half_disc_stays_filled_without_a_line(self) -> None:
        half_disc, ring = self._group('tabler-outline/percentage-50')
        self.assertEqual((half_disc.get('fill'), half_disc.get('stroke')), ('#1A73E8', 'none'))
        self.assertEqual((ring.get('fill'), ring.get('stroke')), (None, None))
        for name in ('stroke-linecap', 'stroke-linejoin'):
            self.assertIsNone(half_disc.get(name))
            self.assertEqual(ring.get(name), 'round')

    def test_detail_and_outline_share_the_effective_color_in_drawingml(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            icon_dir = project / 'icons' / 'tabler-outline'
            icon_dir.mkdir(parents=True)
            icon = (ICONS_DIR / 'tabler-outline' / 'percentage-50.svg').read_text(encoding='utf-8')
            (icon_dir / 'percentage-50.svg').write_text(
                icon.replace('fill="currentColor"', "fill = 'CurRentColor'")
                .replace('stroke="none"', "stroke = 'none'")
                .replace('stroke="currentColor"', 'stroke = "CURRENTcolor"'),
                encoding='utf-8',
            )
            slide = project / 'svg_output' / '01.svg'
            slide.parent.mkdir()
            for paint in (
                'fill="#1A73E8"',
                'fill="none" style="stroke:#1A73E8"',
                'fill="none" stroke="#FF0000" style="stroke:#1A73E8"',
                'fill="#FF0000" style="stroke:#1A73E8"',
                'fill="#FF0000" style="fill:#1A73E8"',
            ):
                with self.subTest(paint=paint):
                    slide.write_text(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                        f'<use data-icon="tabler-outline/percentage-50" {paint}/></svg>',
                        encoding='utf-8',
                    )
                    xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=project)
                    detail, ring = ET.fromstring(xml).findall('.//{*}sp/{*}spPr')
                    self.assertEqual(detail.find('{*}solidFill/{*}srgbClr').get('val'), '1A73E8')
                    self.assertIsNotNone(detail.find('{*}ln/{*}noFill'))
                    self.assertIsNotNone(ring.find('{*}noFill'))
                    self.assertEqual(ring.find('{*}ln/{*}solidFill/{*}srgbClr').get('val'), '1A73E8')

    def test_inline_none_suppresses_the_outline_stroke(self) -> None:
        elements, style, base_size = extract_paths_from_icon(
            ICONS_DIR / 'tabler-outline/percentage-50.svg',
        )
        attrs = parse_use_element(
            '<use data-icon="tabler-outline/percentage-50" fill="none" stroke="#FF0000" style="stroke:none"/>'
        )
        group = ET.fromstring(generate_icon_group(attrs, elements, style, base_size))
        self.assertEqual(group.get('stroke'), 'none')
        self.assertEqual(group[0].get('fill'), 'none')
        self.assertIsNone(group[1].get('stroke'))

    def test_filled_dot_keeps_the_inherited_line(self) -> None:
        dot = self._group('tabler-outline/accessible')[-1]
        self.assertEqual((dot.get('fill'), dot.get('stroke')), ('#1A73E8', None))

    def test_home_keeps_round_caps_and_joins_through_drawingml(self) -> None:
        group = self._group('tabler-outline/home')
        self.assertEqual((group.get('fill'), group.get('stroke')), ('none', '#1A73E8'))
        for path in group:
            self.assertEqual((path.get('fill'), path.get('stroke')), (None, None))
            self.assertEqual(path.get('stroke-linecap'), 'round')
            self.assertEqual(path.get('stroke-linejoin'), 'round')
        lines = _export_icon('tabler-outline/home').findall('.//{*}sp/{*}spPr/{*}ln')
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertEqual(line.get('cap'), 'rnd')
            self.assertIsNotNone(line.find('{*}round'))

    def test_outline_inherits_only_valid_defaults_without_overwriting_children(self) -> None:
        icon = (
            '<svg fill="none" stroke="currentColor" '
            'stroke-linecap="square" stroke-linejoin="invalid">'
            '<path d="M1 1h5" stroke-linecap="butt" stroke-linejoin="bevel"/>'
            '<circle cx="4" cy="5" r="2"/></svg>'
        )
        with patch.object(Path, 'read_text', return_value=icon):
            path, circle = self._group('tabler-outline/home')
        self.assertEqual(path.get('stroke-linecap'), 'butt')
        self.assertEqual(path.get('stroke-linejoin'), 'bevel')
        self.assertEqual(circle.get('stroke-linecap'), 'square')
        self.assertIsNone(circle.get('stroke-linejoin'))


class EvenOddIconTests(unittest.TestCase):
    def _assert_original_path_and_rules(self) -> None:
        icon = ICONS_DIR / 'chunk-filled/battery-empty.svg'
        elements, style, _ = extract_paths_from_icon(icon)
        self.assertEqual(style, 'fill')
        original = ET.parse(icon).getroot()[0]
        path = ET.fromstring(elements[0])
        for name in ('d', 'fill-rule', 'clip-rule'):
            self.assertEqual(path.get(name), original.get(name))

    def test_unavailable_pathops_preserves_original_path_and_rules(self) -> None:
        with patch.dict(sys.modules, {'pathops': None}):
            self._assert_original_path_and_rules()

    @unittest.skipUnless(pathops, 'requires skia-pathops')
    def test_failed_simplification_preserves_original_path_and_rules(self) -> None:
        with patch.object(pathops, 'simplify', side_effect=pathops.PathOpsError('failed')):
            self._assert_original_path_and_rules()

    @unittest.skipUnless(pathops, 'requires skia-pathops')
    def test_all_chunk_evenodd_paths_are_normalized(self) -> None:
        checked = 0
        for icon in sorted((ICONS_DIR / 'chunk-filled').glob('*.svg')):
            source = ET.parse(icon).findall('.//{*}path')
            if not any(node.get('fill-rule') == 'evenodd' for node in source):
                continue
            checked += 1
            with self.subTest(icon=icon.name):
                elements, style, _ = extract_paths_from_icon(icon)
                self.assertEqual(style, 'fill')
                paths = ET.fromstring('<g>' + ''.join(elements) + '</g>').findall('path')
                self.assertEqual(len(paths), len(source))
                for original, path in zip(source, paths):
                    if original.get('fill-rule') == 'evenodd':
                        self.assertNotIn('fill-rule', path.attrib)
                        self.assertNotIn('clip-rule', path.attrib)
                        self.assertTrue(shape_boolean._shape_commands(path))
        self.assertGreaterEqual(checked, 233)

    @staticmethod
    def _exported_path(name: str):
        # Read the original EMU coordinates before any SVG importer rounding.
        geometry, = _export_icon(name).findall('.//{*}custGeom/{*}pathLst/{*}path')
        path = pathops.Path(fillType=pathops.FillType.WINDING)
        verbs = {
            'moveTo': path.moveTo, 'lnTo': path.lineTo,
            'cubicBezTo': path.cubicTo, 'close': path.close,
        }
        for command in geometry:
            coords = [int(pt.get(axis)) / EMU_PER_PX for pt in command for axis in ('x', 'y')]
            verbs[command.tag.rsplit('}', 1)[-1]](*coords)
        return path

    def _winding_area(self, path) -> float:
        self.assertEqual(path.fillType, pathops.FillType.WINDING)
        filled = pathops.simplify(path)
        hole, outer = sorted(contour.area for contour in filled.contours)
        self.assertEqual(hole, 80.0)
        self.assertAlmostEqual(filled.area, outer - hole)
        return filled.area

    @unittest.skipUnless(pathops, 'requires skia-pathops')
    def test_winding_preserves_battery_and_mobile_holes_through_drawingml(self) -> None:
        for name in ('chunk-filled/battery-empty', 'chunk-filled/mobile'):
            with self.subTest(icon=name):
                icon = ICONS_DIR / f'{name}.svg'
                original = shape_boolean._shape_commands(ET.parse(icon).getroot()[0])
                source = shape_boolean._commands_to_pathops(original, pathops)
                source.fillType = pathops.FillType.EVEN_ODD
                expected = pathops.simplify(source).area
                elements, _, _ = extract_paths_from_icon(icon)
                commands = shape_boolean._shape_commands(ET.fromstring(elements[0]))
                expanded = shape_boolean._commands_to_pathops(commands, pathops)
                self.assertEqual(self._winding_area(expanded), expected)
                exported = self._winding_area(self._exported_path(name))
                if name == 'chunk-filled/battery-empty':
                    self.assertEqual(exported, 100.0)
                else:
                    # Mobile's rounded outer corners are quantized to integer EMUs.
                    self.assertAlmostEqual(exported, expected, delta=0.001)
