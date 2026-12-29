#!/usr/bin/env python3
"""PPT Master - Spreadsheet content preservation regressions.

Usage: python3 -m unittest tests.test_source_to_md_content_loss_excel
Dependencies: openpyxl
"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, time
from pathlib import Path

from openpyxl import Workbook

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(SCRIPTS_DIR / "source_to_md"))
import excel_to_md  # noqa: E402


class ExcelContentLossTests(unittest.TestCase):
    def test_same_stem_batch_preserves_each_workbook_and_profile(self) -> None:
        for directory_input in (False, True):
            for separate_output in (False, True):
                with self.subTest(directory=directory_input, output=separate_output):
                    with tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        sources = []
                        totals = {"budget.xlsx": 20000, "budget.xlsm": 22500}
                        for name, total in totals.items():
                            workbook = Workbook()
                            workbook.active.append(["Category", "Amount"])
                            workbook.active.append(["Total", total])
                            source = root / name
                            workbook.save(source)
                            workbook.close()
                            sources.append(source)
                        output = root / "output" if separate_output else root
                        arguments = [root] if directory_input else sources
                        if separate_output:
                            arguments += ["-o", output]
                        result = subprocess.run(
                            [sys.executable, str(SCRIPTS_DIR / "source_to_md/excel_to_md.py"),
                             *map(str, arguments)],
                            capture_output=True, text=True, encoding="utf-8", check=False,
                        )
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        self.assertIn("Success: 2/2, Failed: 0", result.stderr)
                        self.assertIn("[INFO] Renamed output for", result.stderr)
                        self.assertEqual(sorted(p.name for p in output.glob("*.md")),
                                         ["budget.md", "budget_2.md"])
                        profiles = sorted(output.glob("*.conversion_profile.json"))
                        self.assertEqual(len(profiles), 2)
                        seen = set()
                        for path in profiles:
                            profile = json.loads(path.read_text(encoding="utf-8"))
                            source_name = profile["source"]["name"]
                            seen.add(source_name)
                            markdown = output / profile["outputs"]["markdown"]
                            self.assertIn(f"| Total | {totals[source_name]} |",
                                          markdown.read_text(encoding="utf-8"))
                            self.assertEqual(path, markdown.with_suffix(".conversion_profile.json"))
                        self.assertEqual(seen, set(totals))

    def _convert(self, workbook, **options):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "book.xlsx"
            workbook.save(source)
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                md = excel_to_md.convert_to_markdown(str(source), **options)
            profile = json.loads(source.with_suffix('.conversion_profile.json').read_text(encoding='utf-8'))
            return md, profile, err.getvalue()

    def test_f21_fractional_seconds_are_preserved(self) -> None:
        wb = Workbook()
        wb.active.append(['Datetime', 'Time'])
        wb.active.append([datetime(2026, 10, 5, 12, 34, 56, 789000), time(12, 34, 56, 789000)])
        md, _, _ = self._convert(wb)
        self.assertIn('2026-10-05 12:34:56.789', md)
        self.assertIn('| 12:34:56.789', md)

    def test_f22_percent_and_identifier_formats_are_preserved(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Percent', 'Identifier'])
        sheet.append([0.15, 123])
        sheet['A2'].number_format = '0%'
        sheet['B2'].number_format = '000000'
        md, _, _ = self._convert(wb)
        self.assertIn('| 15% | 000123 |', md)

    def test_zero_section_signed_padding_and_optional_percent_digits(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Location', 'Adjustment', 'Growth', 'Rate'])
        sheet.append([0, -42, 0.125, 0])
        sheet.append([123, -42.25, -0.036, 0.25])
        for row in (2, 3):
            sheet[f'A{row}'].number_format = '0;-0;000000'
            sheet[f'B{row}'].number_format = '000000;[Red]-000000'
            sheet[f'C{row}'].number_format = '#0.00%'
            sheet[f'D{row}'].number_format = '0%;-0%;0.00'
        md, profile, _ = self._convert(wb)
        self.assertIn('| 000000 | -000042 | 12.5% | 0 |', md)
        self.assertIn('| 123 | -42.25 | -3.6% | 25% |', md)
        self.assertFalse(profile['warnings'])

    def test_conditional_formats_stay_raw_and_warn_for_negative_values(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Delta', 'Code', 'Margin'])
        sheet.append([-0.125, -5, -0.5])
        sheet['A2'].number_format = '[<0]0.000;#0%'
        sheet['B2'].number_format = '[<0]0;[Red]-000000'
        sheet['C2'].number_format = '[<0]0.00%;0.00'
        md, profile, err = self._convert(wb)
        self.assertIn('| -0.125 | -5 | -0.5 |', md)
        self.assertNotIn('-12.5%', md)
        self.assertNotIn('-000005', md)
        self.assertTrue(profile['warnings'])
        self.assertIn('[<0]0.000;#0%', err)
        self.assertIn('[<0]0;[Red]-000000', err)
        self.assertIn('[<0]0.00%;0.00', err)

    def test_f22_percent_scales_excel_precision_without_binary_noise(self) -> None:
        # openpyxl reads 17-digit floats; Excel itself holds 15 significant digits.
        self.assertEqual(excel_to_md._format_number(0.19497971117842003, "0.00%"), "19.497971117842%")
        self.assertEqual(excel_to_md._format_number(0.1 + 0.2, "0%"), "30%")

    def test_f22_unsupported_format_retains_value_and_format_with_warning(self) -> None:
        wb = Workbook()
        wb.active.append(['Amount'])
        wb.active.append([123.456])
        wb.active['A2'].number_format = '"kg "0.00'
        md, profile, err = self._convert(wb)
        self.assertIn('123.456', md)
        self.assertIn('"kg "0.00', md)
        self.assertIn('(1 cells)', md)
        self.assertTrue(profile['warnings'])
        self.assertIn('number format', err)

    def _hidden_workbook(self):
        wb = Workbook()
        wb.active.append(['Public'])
        for name, state in [('Appendix', 'hidden'), ('Internal', 'veryHidden')]:
            sheet = wb.create_sheet(name)
            sheet.append(['HIDDEN_BODY_' + name])
            sheet.sheet_state = state
        return wb

    def test_s01_hidden_sheets_are_named_and_warned_by_default(self) -> None:
        md, profile, err = self._convert(self._hidden_workbook())
        for name in ['Appendix', 'Internal']:
            self.assertIn(name, md)
            self.assertIn(name, err)
            self.assertIn(name, ' '.join(profile['warnings']))
            self.assertNotIn('HIDDEN_BODY_' + name, md)

    def test_s01_include_hidden_exports_and_marks_sheets(self) -> None:
        md, profile, _ = self._convert(self._hidden_workbook(), include_hidden=True)
        for name in ['Appendix', 'Internal']:
            self.assertIn('## Sheet: ' + name + ' (hidden)', md)
            self.assertIn('HIDDEN_BODY_' + name, md)
        self.assertFalse(profile['warnings'])

    def test_s01_include_hidden_is_forwarded_by_unified_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'book.xlsx'
            self._hidden_workbook().save(source)
            proc = subprocess.run([sys.executable, str(SCRIPTS_DIR / 'source_to_md.py'), str(source),
                                   '--include-hidden', '--json'], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn('HIDDEN_BODY_Appendix', source.with_suffix('.md').read_text(encoding='utf-8'))

    def test_s02_merged_values_are_copied_with_shared_value_annotation(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Amount', 'Item'])
        sheet.append([3000000, 'First'])
        sheet['B3'] = 'Second'
        sheet['A2'].number_format = '#,##0'
        sheet.merge_cells('A2:A3')
        md, _, _ = self._convert(wb)
        self.assertIn('| 3000000 | First |', md)
        self.assertIn('| 3000000 | Second |', md)
        self.assertIn('> Merged cells: A2:A3 (shared value)', md)

    def test_display_formats_never_round_or_emit_per_cell_notes(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Amount', 'Format'])
        formats = ['0', '0.00', '#,##0', '#,##0.00', '0.00_', '0_', '"USD "0.00',
                   '_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)', '@']
        for fmt in formats:
            sheet.append([74083.6551, fmt])
            sheet.cell(sheet.max_row, 1).number_format = fmt
        md, profile, err = self._convert(wb)
        self.assertEqual(md.count('| 74083.6551 |'), len(formats))
        self.assertFalse(profile['warnings'])
        self.assertEqual(err, '')
        self.assertNotIn('number format', md)

    def test_percentages_keep_full_precision(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Percent'])
        for value in (0.036, 0.551282051282051, -0.036, 1.00001):
            sheet.append([value])
            sheet.cell(sheet.max_row, 1).number_format = '0.00%'
        md, _, _ = self._convert(wb)
        for value in ('3.6%', '55.1282051282051%', '-3.6%', '100.001%'):
            self.assertIn('| ' + value + ' |', md)

    def test_identifier_does_not_round_fractional_values(self) -> None:
        wb = Workbook()
        wb.active.append(['Identifier'])
        for value in (123.456, -123):
            wb.active.append([value])
            wb.active.cell(wb.active.max_row, 1).number_format = '000000'
        md, _, _ = self._convert(wb)
        self.assertIn('| 123.456 |', md)
        self.assertIn('| -000123 |', md)

    def test_unknown_semantic_formats_are_summarized_once_per_sheet(self) -> None:
        wb = Workbook()
        wb.active.append(['Amount'])
        for fmt in ('"kg "0.00', '"kg "0.00', '0.00"m"'):
            wb.active.append([123.456])
            wb.active.cell(wb.active.max_row, 1).number_format = fmt
        md, profile, err = self._convert(wb)
        self.assertEqual(md.count('unsupported number formats:'), 1)
        self.assertIn('(2 cells)', md)
        self.assertIn('(1 cells)', md)
        self.assertEqual(len(profile['warnings']), 1)
        self.assertEqual(err.count('[WARN]'), 1)

    def test_text_merges_do_not_emit_annotations(self) -> None:
        wb = Workbook()
        wb.active.append(['Title', None])
        wb.active.merge_cells('A1:B1')
        wb.active.append(['Amount', 'Item'])
        wb.active.append([12, 'Data'])
        md, _, _ = self._convert(wb)
        self.assertIn('Title', md)
        self.assertNotIn('Merged cells:', md)

    def test_percent_sections_and_color_keep_precision(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Percent'])
        for value, fmt in ((0.036, r'\+0%;\-0%'), (-0.036, r'\+0%;\-0%'),
                           (0.551282051282051, '0.00%;[Red](0.00%)')):
            sheet.append([value])
            sheet.cell(sheet.max_row, 1).number_format = fmt
        md, profile, _ = self._convert(wb)
        for value in ('3.6%', '-3.6%', '55.1282051282051%'):
            self.assertIn('| ' + value + ' |', md)
        self.assertFalse(profile['warnings'])

    def test_caption_blank_spacer_rows_preserve_header_alignment_and_formats(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Q4 Revenue Report', None, None])
        sheet.merge_cells('A1:C1')
        sheet.append([None, None, None])
        sheet.append(['Source: Internal Finance', None, None])
        sheet.merge_cells('A3:C3')
        sheet.append([None, None, None])
        sheet.append(['Region', 'Revenue', 'Growth'])
        sheet.append(['North', 1200, 0.15])
        sheet.append(['South', 950, -0.045])
        sheet['C6'].number_format = '0.0 %'
        sheet['C7'].number_format = '#,##0.0 %;[Red](#,##0.0 %)'

        md, profile, err = self._convert(wb)
        self.assertIn('> Q4 Revenue Report\n\n> Source: Internal Finance\n', md)
        self.assertNotIn('|  |  |  |', md)
        self.assertIn('| Region | Revenue | Growth |\n| --- | ---: | ---: |', md)
        self.assertIn('| North | 1200 | 15% |', md)
        self.assertIn('| South | 950 | -4.5% |', md)
        self.assertFalse(profile['warnings'])
        self.assertEqual(err, '')

    def test_none_number_format_falls_back_to_general(self) -> None:
        self.assertIsNone(excel_to_md._format_number(42, None))
        self.assertFalse(excel_to_md._format_needs_warning(42, None))
        self.assertEqual(excel_to_md._format_number(0.125, '0.0 %'), '12.5%')

    def test_sparse_corner_header_after_spacer_stays_table_header(self) -> None:
        wb = Workbook()
        sheet = wb.active
        sheet.append(['Q4 Summary', None])
        sheet.merge_cells('A1:B1')
        sheet.append([None, None])
        sheet.append([None, 'Revenue'])
        sheet.append(['North', 1200])
        sheet.append(['South', 950])

        md, profile, err = self._convert(wb)
        self.assertIn('> Q4 Summary\n', md)
        self.assertNotIn('> Revenue', md)
        self.assertIn('|  | Revenue |\n| --- | ---: |', md)
        self.assertIn('| North | 1200 |', md)
        self.assertFalse(profile['warnings'])
        self.assertEqual(err, '')

    def test_many_blank_spacers_peel_in_linear_time(self) -> None:
        rows = [['Title', '']] + [['', ''] for _ in range(2000)] + [['Region', 'Growth'], ['North', 0.15]]
        formats = [['General', 'General'] for _ in range(len(rows))]
        formats[-1][1] = '0.0 %'
        captions, table_rows = excel_to_md._split_caption_rows(
            rows, 1, 1, {}, number_formats=formats,
        )
        self.assertEqual(captions, ['Title'])
        self.assertEqual(table_rows, [['Region', 'Growth'], ['North', 0.15]])
