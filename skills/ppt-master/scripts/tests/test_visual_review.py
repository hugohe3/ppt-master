#!/usr/bin/env python3
"""PPT Master - Visual review pixel warnings

Exercise PNG checks and the renderer summary offline.

Usage:
    python3 -m unittest tests.test_visual_review

Examples:
    python3 -m unittest tests.test_visual_review.PixelHealthTests

Dependencies:
    Pillow and the local visual review renderer.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import visual_review  # noqa: E402


def _png(image):
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def _bands(percent, color, background='white'):
    image = Image.new('RGB', (200, 100), background)
    image.paste(color, (0, 0, round(2 * percent), 100))
    return _png(image)


class PixelHealthTests(unittest.TestCase):
    def test_discover_live_preview_before_explicit_url_override(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(visual_review, "process_alive", return_value=True),
        ):
            project = Path(directory)
            lock = project / "live_preview" / "lock.json"
            lock.parent.mkdir()
            lock.write_text('{"port": 6123, "pid": 123}', encoding="utf-8")
            self.assertEqual(visual_review.discover_server_url(project), "http://127.0.0.1:6123")
        usage = visual_review.__doc__
        self.assertLess(usage.index("live_preview/lock.json"), usage.index("--server-url http://localhost:6060"))

    def test_normal_layout_sparse_quote_and_primary_color_composition(self):
        normal = Image.new('RGB', (640, 360), 'white')
        draw = ImageDraw.Draw(normal)
        draw.rectangle((32, 44, 280, 68), fill='#102030')
        for y in range(112, 274, 36):
            draw.rectangle((32, y, 321, y + 10), fill='#566777')
        draw.rectangle((360, 60, 600, 300), fill='#F6BA79')

        quote = Image.new('RGB', (1280, 720), 'white')
        caption = Image.new('RGB', (120, 18), 'white')
        ImageDraw.Draw(caption).text((0, 0), 'Less, but better.', fill='black')
        quote.paste(caption.resize((360, 54)), (460, 333))

        bauhaus = Image.new('RGB', normal.size, '#FFF9ED')
        draw = ImageDraw.Draw(bauhaus)
        draw.ellipse((5, 5, 260, 260), fill='#FF0000')
        draw.polygon([(240, 270), (330, 50), (490, 270)], fill='#FFFF00')
        draw.rectangle((490, 90, 635, 310), fill='#0000FF')
        draw.line((24, 325, 620, 325), width=12, fill='black')
        for image in (normal, quote, bauhaus):
            self.assertEqual(visual_review.inspect_png(_png(image)), (False, []))

    def test_white_black_and_nearly_uniform_across_histogram_buckets(self):
        for color in ('white', 'black'):
            with self.subTest(color=color):
                png = _bands(0.5, '#878787', color)
                blank, warnings = visual_review.inspect_png(png)
                self.assertTrue(blank)
                self.assertTrue(visual_review.is_all_background(png))
                self.assertEqual(warnings, ['PNG rendered but is all-background'])

        # A difference of eight can cross a legacy 4-bit color bucket boundary.
        for base in (16, 240):
            with self.subTest(base=base):
                png = _bands(40, (base - 8,) * 3, (base,) * 3)
                blank, warnings = visual_review.inspect_png(png)
                self.assertFalse(blank)
                self.assertEqual(len(warnings), 1)
                self.assertIn('nearly uniform', warnings[0])

    def test_strict_coverage_thresholds_and_high_contrast_exception(self):
        for coverage, warn in ((98.5, False), (99, True)):
            image = Image.new('RGB', (200, 100), '#F0F0F0')
            image.paste('#EFEFEF', (0, 0, 80, 100))
            image.paste('#DCDCDC', (round(coverage * 2), 0, 200, 100))
            blank, warnings = visual_review.inspect_png(_png(image))
            self.assertFalse(blank)
            self.assertEqual(bool(warnings), warn)
        self.assertEqual(visual_review.inspect_png(_bands(1.5, 'black')), (False, []))
        self.assertEqual(visual_review.inspect_png(_bands(55, 'red')), (False, []))
        self.assertEqual(visual_review.inspect_png(_bands(75, '#CA3344')), (False, []))
        blank, warnings = visual_review.inspect_png(_bands(55.5, '#FF00FF'))
        self.assertFalse(blank)
        self.assertEqual(len(warnings), 1)
        self.assertIn('high saturation', warnings[0])

    def test_fine_complementary_stripes_do_not_average_to_gray(self):
        image = Image.frombytes('RGB', (1280, 360), b'\xff\x00\x00\x00\xff\xff' * (640 * 360))
        blank, warnings = visual_review.inspect_png(_png(image))
        self.assertFalse(blank)
        self.assertEqual(len(warnings), 1)
        self.assertIn('high saturation', warnings[0])

    def _render(self, screenshots, *options):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        project = Path(directory.name)
        (project / 'svg_output').mkdir()
        for index in range(1, len(screenshots) + 1):
            (project / 'svg_output' / f'{index:02d}.svg').write_text('<svg/>', encoding='utf-8')

        api = MagicMock()
        browser = api.sync_playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.screenshot.side_effect = screenshots
        modules = {'playwright': MagicMock(), 'playwright.sync_api': api}
        argv = ['visual_review.py', str(project), '--server-url', 'http://localhost', *options]
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"/>'
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.dict(sys.modules, modules),
            patch.dict('os.environ', PPT_MASTER_FONT_CACHE_DIR=str(project / 'empty-fonts')),
            patch.object(sys, 'argv', argv),
            patch.object(visual_review, 'check_server'),
            patch.object(visual_review, 'fetch_slide_content', return_value=svg),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = visual_review.main()
        return code, json.loads(out.getvalue()), err.getvalue().splitlines()

    def test_contact_sheet_is_opt_in_and_uses_the_preview_directory(self) -> None:
        screenshot = _bands(50, 'black')
        code, summary, _ = self._render([screenshot])
        self.assertEqual(code, 0)
        self.assertNotIn('contact_sheet', summary)
        self.assertFalse((Path(summary['project']) / '.preview/contact_sheet.png').exists())

        code, summary, _ = self._render([screenshot], '--contact-sheet')
        self.assertEqual(code, 0)
        sheet = Path(summary['project']) / '.preview/contact_sheet.png'
        self.assertEqual(summary['contact_sheet'], str(sheet))
        with Image.open(sheet) as image:
            self.assertEqual(image.format, 'PNG')
            self.assertLess(max(image.getpixel((1, 1))), 100)

    def test_contact_sheet_keeps_landscape_and_portrait_proportions(self) -> None:
        colors = [(35, 91, 203), (124, 35, 105)]
        screenshots = [_png(Image.new('RGB', size, color))
                       for size, color in zip([(800, 600), (600, 800)], colors)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'review' / 'sheet.png'
            code, summary, _ = self._render(screenshots, '--contact-sheet', str(path))
            self.assertEqual(code, 0)
            self.assertEqual(summary['contact_sheet'], str(path))
            with Image.open(path) as sheet:
                for color, ratio in zip(colors, (4 / 3, 3 / 4)):
                    mask = sheet.getchannel('R').point(lambda value: 255 if value == color[0] else 0)
                    # Isolate the slide color from the antialiased header and badges.
                    for channel, value in zip(('G', 'B'), color[1:]):
                        mask.paste(0, mask=sheet.getchannel(channel).point(lambda v: 255 if v != value else 0))
                    left, top, right, bottom = mask.getbbox()
                    self.assertAlmostEqual((right - left) / (bottom - top), ratio, places=2)
                    self.assertEqual(mask.histogram()[255], (right - left) * (bottom - top))

    def test_contact_sheet_uses_only_successful_renders(self) -> None:
        code, summary, _ = self._render(
            [RuntimeError('failed'), _bands(50, 'black')], '--contact-sheet',
        )
        self.assertEqual((code, summary['rendered']), (4, 1))
        self.assertTrue(Path(summary['contact_sheet']).is_file())
        code, summary, _ = self._render([RuntimeError('failed')], '--contact-sheet')
        self.assertEqual(code, 4)
        self.assertNotIn('contact_sheet', summary)
        self.assertFalse((Path(summary['project']) / '.preview/contact_sheet.png').exists())

    def test_missing_pillow_reports_a_sheet_failure_and_keeps_the_render(self) -> None:
        screenshot = _bands(50, 'black')
        with patch.dict(sys.modules, {'PIL': None}):
            code, summary, lines = self._render([screenshot], '--contact-sheet')
        self.assertEqual((code, summary['rendered'], summary['failed']), (4, 1, 0))
        self.assertNotIn('contact_sheet', summary)
        self.assertIn('pip install Pillow', '\n'.join(lines))

    def test_only_affected_pages_print_and_warnings_never_fail_rendering(self):
        code, summary, lines = self._render([
            _bands(40, 'black'), _bands(40, '#EFEFEF', '#F0F0F0'),
            _bands(70, 'red'), _bands(100, 'black'),
        ])
        self.assertEqual(code, 0)
        self.assertEqual((summary['rendered'], summary['failed'], summary['all_background']), (4, 0, 1))
        self.assertTrue(all(page['ok'] for page in summary['pages']))
        self.assertEqual([line.split(':')[0] for line in lines], [
            '[WARN] 02.svg', '[WARN] 03.svg', '[WARN] 04.svg',
        ])
        self.assertIn('nearly uniform', lines[0])
        self.assertIn('high saturation', lines[1])

    def test_optional_pixel_analysis_and_actual_screenshot_failure_are_distinct(self):
        with patch.object(visual_review, 'inspect_png', side_effect=RuntimeError('unreadable sample')):
            code, summary, lines = self._render([_bands(50, 'black')])
        self.assertEqual((code, summary['failed']), (0, 0))
        self.assertFalse(summary['pages'][0]['all_background'])
        self.assertNotIn('error', summary['pages'][0])
        self.assertIn('[WARN]', lines[0])
        code, summary, lines = self._render([RuntimeError('screenshot failed')])
        self.assertEqual((code, summary['failed']), (4, 1))
        self.assertIn('[FAIL]', lines[0])
