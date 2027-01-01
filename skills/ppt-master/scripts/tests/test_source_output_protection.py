#!/usr/bin/env python3
"""Regressions for source aliases in unified and direct conversion batches."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import source_to_md
import ppt_to_md
from _batch import run_path_batch


class SourceOutputProtectionTests(unittest.TestCase):
    def test_pptx_asset_dir_cannot_contain_input_or_its_link(self) -> None:
        for alias in ('none', 'link-in', 'link-out'):
            with self.subTest(alias=alias), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                assets = root / 'report_files'
                assets.mkdir()
                manifest = assets / 'image_manifest.json'
                manifest.write_bytes(b'[]')
                inside, outside = assets / 'original.pptx', root / 'outside.pptx'
                target = outside if alias == 'link-out' else inside
                ppt_to_md.Presentation().save(target)
                original = target.read_bytes()
                source = outside if alias == 'link-in' else inside
                if source != target:
                    source.symlink_to(target)
                output = root / 'report.md'
                with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, 'asset directory.*input'):
                    ppt_to_md.convert_presentation_to_markdown(str(source), str(output))
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(manifest.read_bytes(), b'[]')
                self.assertFalse(output.exists())

    def test_pptx_batches_check_other_inputs_before_any_conversion(self) -> None:
        for backend, suffix in ((ppt_to_md, '.pptx'), (source_to_md, '.txt')):
            with self.subTest(backend=backend.__name__), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                first = root / 'report.pptx'
                ppt_to_md.Presentation().save(first)
                assets = root / 'report_files'
                assets.mkdir()
                (assets / 'image_manifest.json').write_bytes(b'[]')
                second = assets / ('next' + suffix)
                second.write_bytes(b'original')
                with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()):
                    self.assertEqual(backend.main([str(first), str(second)]), 1)
                self.assertIn('contains input', err.getvalue())
                self.assertIn(str(second), err.getvalue())
                self.assertEqual(second.read_bytes(), b'original')
                self.assertFalse(first.with_suffix('.md').exists())

    def test_unreadable_pptx_preserves_previous_assets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'report.pptx'
            source.write_bytes(b'not a presentation')
            assets = root / 'report_files'
            assets.mkdir()
            manifest = assets / 'image_manifest.json'
            manifest.write_bytes(b'[{"filename":"old.png"}]')
            (assets / 'old.png').write_bytes(b'previous')
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(ppt_to_md.main([str(source)]), 1)
            self.assertTrue(manifest.is_file())
            self.assertEqual((assets / 'old.png').read_bytes(), b'previous')

    def test_default_source_aliases_are_rejected_before_dispatch(self) -> None:
        for suffix in ('.docx', '.xlsx'):
            for kind in ('symlink', 'hardlink'):
                with self.subTest(suffix=suffix, kind=kind), tempfile.TemporaryDirectory() as tmp:
                    source = Path(tmp) / f'source{suffix}'
                    source.write_bytes(b'original')
                    output = source.with_suffix('.md')
                    if kind == 'symlink':
                        output.symlink_to(source)
                    else:
                        os.link(source, output)
                    with patch.object(source_to_md, 'dispatch_single') as convert, \
                            redirect_stderr(io.StringIO()) as err:
                        self.assertEqual(source_to_md.main([str(source)]), 1)
                    convert.assert_not_called()
                    self.assertIn('Choose a different -o path', err.getvalue())
                    self.assertEqual(source.read_bytes(), b'original')

    def test_directory_hardlink_to_another_input_rejects_whole_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first, second = root / 'first.docx', root / 'second.xlsx'
            first.write_bytes(b'first')
            second.write_bytes(b'second')
            output = root / 'out'
            output.mkdir()
            os.link(second, output / 'first.md')
            with patch.object(source_to_md, 'dispatch_single') as convert, redirect_stderr(io.StringIO()):
                self.assertEqual(source_to_md.main([str(first), str(second), '-o', str(output)]), 1)
            convert.assert_not_called()
            self.assertEqual(second.read_bytes(), b'second')

    def test_directory_symlink_keeps_existing_rename_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source.docx'
            source.write_bytes(b'original')
            source.with_suffix('.md').symlink_to(source)
            with patch.object(source_to_md, 'dispatch_single', return_value=0) as convert, \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(source_to_md.main([str(source), '-o', tmp]), 0)
            self.assertEqual(convert.call_args.args[2], str(Path(tmp) / 'source_2.md'))
            self.assertEqual(source.read_bytes(), b'original')

    def test_explicit_aliases_remain_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source.xlsx'
            source.write_bytes(b'original')
            output = Path(tmp) / 'alias.md'
            os.link(source, output)
            with patch.object(source_to_md, 'dispatch_single') as convert, redirect_stderr(io.StringIO()):
                self.assertEqual(source_to_md.main([str(source), '-o', str(output)]), 1)
            convert.assert_not_called()
            self.assertEqual(source.read_bytes(), b'original')

    def test_own_markdown_passthrough_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source.md'
            source.write_text('# Original\n', encoding='utf-8')
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(source_to_md.main([str(source)]), 0)
            self.assertEqual(source.read_text(encoding='utf-8'), '# Original\n')

    def test_direct_batch_preflights_all_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / 'first.docx', Path(tmp) / 'second.docx'
            first.write_bytes(b'first')
            second.write_bytes(b'second')
            os.link(first, second.with_suffix('.md'))
            with patch('builtins.print'), patch.object(source_to_md, 'dispatch_single') as convert:
                self.assertEqual(run_path_batch([str(first), str(second)], {'.docx'}, None, convert), 1)
            convert.assert_not_called()
            self.assertFalse(first.with_suffix('.md').exists())
            self.assertEqual(first.read_bytes(), b'first')

    def test_unrelated_default_output_can_still_be_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source.docx'
            source.write_bytes(b'original')
            source.with_suffix('.md').write_text('old', encoding='utf-8')
            def convert(input_path, output_path):
                output_path.write_text('converted', encoding='utf-8')
                return True
            self.assertEqual(run_path_batch([str(source)], {'.docx'}, None, convert), 0)
            self.assertEqual(source.with_suffix('.md').read_text(), 'converted')
            self.assertEqual(source.read_bytes(), b'original')
