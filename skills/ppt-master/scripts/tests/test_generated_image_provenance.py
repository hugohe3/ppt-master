#!/usr/bin/env python3
"""Unit tests for automatic AI image and sliced-sheet provenance recording."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import image_gen  # noqa: E402
import slice_images  # noqa: E402
from svg_quality.image_references import read_image_sources_manifest  # noqa: E402


class GeneratedImageProvenanceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "demo_project"
        (self.project / "svg_output").mkdir(parents=True)
        self.images = self.project / "images"
        self.images.mkdir()

    def test_manifest_generation_and_slicing_record_valid_provenance(self) -> None:
        manifest_path = self.images / "image_prompts.json"
        manifest = {
            "version": 1,
            "items": [
                {
                    "filename": "ground_light.png",
                    "prompt": "Warm matte gallery paper texture",
                    "aspect_ratio": "16:9",
                    "page_role": "backdrop",
                    "text_policy": "none",
                    "status": "Pending",
                },
                {
                    "filename": "motifs_sheet.png",
                    "prompt": "2x2 minimal architectural line sketches on flat green background",
                    "aspect_ratio": "1:1",
                    "page_role": "illustration_sheet",
                    "text_policy": "none",
                    "status": "Pending",
                },
            ],
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        def fake_generate(**kwargs):
            out = Path(kwargs["output_dir"]) / kwargs["filename"]
            if out.name == "motifs_sheet.png":
                sheet = Image.new("RGB", (200, 200), (255, 255, 255))
                for r in range(2):
                    for c in range(2):
                        for x in range(c * 100 + 25, c * 100 + 75):
                            for y in range(r * 100 + 25, r * 100 + 75):
                                sheet.putpixel((x, y), (30, 60, 90))
                sheet.save(out)
            else:
                Image.new("RGB", (160, 90), (244, 240, 232)).save(out)
            return str(out)

        backend = SimpleNamespace(
            BACKEND_NAME="gemini",
            SUPPORTS_BACKGROUND=True,
            SUPPORTS_REFERENCE_IMAGE=True,
            generate=fake_generate,
        )
        ok, failed, skipped = image_gen._run_manifest(
            manifest,
            str(manifest_path),
            backend,
            initial_concurrency=1,
            image_size="1K",
            output_dir=str(self.images),
            model="nano-banana-test",
            backend_name="gemini",
        )
        self.assertEqual((ok, failed, skipped), (2, 0, 0))

        written = slice_images.slice_sheet(
            self.images / "motifs_sheet.png",
            2,
            2,
            self.images,
            names=["m1.png", "m2.png", "m3.png", "m4.png"],
        )
        self.assertEqual(len(written), 4)

        sources_path = self.images / "image_sources.json"
        self.assertTrue(sources_path.is_file())
        payload, error = read_image_sources_manifest(sources_path)
        self.assertIsNone(error)
        by_name = {item["filename"]: item for item in payload["items"]}
        self.assertEqual(
            set(by_name),
            {"ground_light.png", "motifs_sheet.png", "m1.png", "m2.png", "m3.png", "m4.png"},
        )
        self.assertEqual(by_name["ground_light.png"]["provider"], "ai:gemini")
        self.assertEqual(by_name["ground_light.png"]["generated_by"], "image_gen.py")
        self.assertEqual(by_name["ground_light.png"]["model"], "nano-banana-test")
        self.assertIs(by_name["ground_light.png"]["attribution_required"], False)
        self.assertNotIn("derived_from", by_name["ground_light.png"])

        self.assertEqual(by_name["m1.png"]["provider"], "slice_images")
        self.assertEqual(by_name["m1.png"]["generated_by"], "slice_images.py")
        self.assertEqual(by_name["m1.png"]["source_sheet"], "motifs_sheet.png")
        self.assertEqual(by_name["m1.png"]["grid"], "2x2")
        self.assertNotIn("derived_from", by_name["m1.png"])

    def test_outside_project_directory_does_not_create_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            out_dir = Path(scratch)
            sheet = out_dir / "sheet.png"
            Image.new("RGB", (100, 100), (200, 200, 200)).save(sheet)
            slice_images.slice_sheet(sheet, 1, 2, out_dir, names=["a.png", "b.png"])
            self.assertFalse((out_dir / "image_sources.json").exists())


if __name__ == "__main__":
    unittest.main()
