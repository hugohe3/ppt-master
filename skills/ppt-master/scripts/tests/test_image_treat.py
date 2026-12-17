#!/usr/bin/env python3
"""Exercise focal cropping through the image treatment CLI."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import (
    Image,
    ImageCms,
    ImageEnhance,
    ImageFilter,
    ImageOps,
)

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import image_treat  # noqa: E402


class FocalCropTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.images = self.root / "images"
        self.images.mkdir()
        self.source = self.images / "photo.png"
        self.photo = Image.new("RGB", (96, 80))
        self.addCleanup(self.photo.close)
        self.photo.putdata([(x * 2, y * 3, (x * y) % 256) for y in range(80) for x in range(96)])
        self.photo.save(self.source)

    def _derive(self, output: str, *args: str) -> Image.Image:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = image_treat.main([str(self.root), self.source.name, "--output", output, *args])
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertEqual(stdout.getvalue().strip(), str(self.images / output))
        return Image.open(self.images / output)

    def _assert_pixels(self, actual: Image.Image, expected: Image.Image) -> None:
        self.assertEqual(actual.mode, expected.mode)
        self.assertEqual(actual.size, expected.size)
        self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_aspect_and_focal_use_the_largest_unscaled_source_region(self) -> None:
        original = self.source.read_bytes()
        cases = (
            ("3:4", "0,0", (0, 0, 60, 80)),
            ("3:4", "1,1", (36, 0, 96, 80)),
            ("3:4", "0.25,1", (9, 0, 69, 80)),
            ("16:9", "0,0", (0, 0, 96, 54)),
            ("16:9", "1,1", (0, 26, 96, 80)),
            ("1.5:1", None, (0, 8, 96, 72)),
            ("960x540", None, (0, 13, 96, 67)),
            ("920x228", None, (0, 28, 96, 52)),  # 23.79 px rounds to 24.
            ("6:5", None, (0, 0, 96, 80)),
        )
        for index, (aspect, focal, box) in enumerate(cases):
            args = ["--crop-aspect", aspect]
            if focal is not None:
                args.extend(["--focal", focal])
            with self.subTest(aspect=aspect, focal=focal), self._derive(f"crop{index}.png", *args) as crop:
                self._assert_pixels(crop, self.photo.crop(box))
        self.assertEqual(self.source.read_bytes(), original)

    def test_crop_keeps_alpha_and_icc_after_orientation_without_upscaling(self) -> None:
        icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        self.photo.putalpha(self.photo.getchannel("G"))
        exif = Image.Exif()
        exif[274] = 6
        self.photo.save(self.source, icc_profile=icc, exif=exif)
        expected = self.photo.transpose(Image.Transpose.ROTATE_270).crop((0, 16, 80, 96))
        with self._derive("crop.png", "--fit", "200x200", "--crop-aspect", "1:1", "--focal", "0,1") as crop:
            self.assertEqual(crop.info["icc_profile"], icc)
            self._assert_pixels(crop, expected)

    def test_oversized_fit_does_not_bypass_crop_for_jpeg(self) -> None:
        self.source = self.images / "photo.jpg"
        self.photo.save(self.source)
        with self._derive("derived.jpg", "--crop-aspect", "3:4", "--fit", "900x1200") as crop:
            self.assertEqual(crop.format, "JPEG")
            self.assertEqual(crop.size, (60, 80))

    def test_opaque_region_keeps_png_alpha_and_allows_jpeg(self) -> None:
        self.photo.putalpha(255)
        self.photo.putpixel((0, 0), (0, 0, 0, 0))
        self.photo.save(self.source)
        args = ["--crop-aspect", "3:4", "--focal", "1,0"]
        with self._derive("opaque.png", *args) as crop:
            self._assert_pixels(crop, self.photo.crop((36, 0, 96, 80)))
        with self._derive("opaque.jpg", *args) as crop:
            self.assertEqual(crop.mode, "RGB")

    def test_ordered_treatments_and_web_provenance(self) -> None:
        source_item = {
            "filename": self.source.name,
            "width": 96,
            "height": 80,
            "provider": "wikimedia",
            "license_name": "CC BY 4.0",
            "license_tier": "attribution-required",
            "attribution_required": True,
            "author": "Photographer",
            "source_page_url": "https://example.org/photo",
            "attribution_text": "photo.png — Photographer",
        }
        manifest = self.images / "image_sources.json"
        manifest.write_text(json.dumps({"items": [source_item]}), encoding="utf-8")
        expected = self.photo.crop((36, 0, 96, 80))
        expected = ImageEnhance.Brightness(expected).enhance(0.8)
        expected = ImageEnhance.Contrast(expected).enhance(1.3)
        expected = ImageOps.colorize(ImageOps.grayscale(expected), "#14213D", "#FCA311")
        expected = expected.filter(ImageFilter.GaussianBlur(2)).resize((30, 40), Image.Resampling.LANCZOS)
        with self._derive(
            "derived.png", "--fit", "30x40", "--blur", "2", "--duotone", "#14213D", "#FCA311",
            "--contrast", "1.3", "--brightness", "0.8", "--focal", "1,0", "--crop-aspect", "3:4",
        ) as crop:
            self._assert_pixels(crop, expected)
            self.assertTrue(crop.info.get("icc_profile"))

        original, derived = json.loads(manifest.read_text(encoding="utf-8"))["items"]
        self.assertEqual(original, source_item)
        treatments = derived.pop("treatments")
        self.assertEqual(derived, {
            **source_item,
            "filename": "derived.png",
            "derived_from": self.source.name,
            "width": 30,
            "height": 40,
            "attribution_text": "derived.png — Photographer",
        })
        self.assertEqual([entry["operation"] for entry in treatments], [
            "crop_aspect", "brightness", "contrast", "duotone", "blur", "fit",
        ])
        self.assertEqual(treatments[0], {"operation": "crop_aspect", "aspect": "3:4", "focal": [1, 0]})

    def test_invalid_crop_and_focal_fail_before_writing(self) -> None:
        cases = [
            ["--crop-aspect", spec] for spec in ("16", "0:1", "1:0", "3x0", "nan:1", "inf:1", "1:2:3")
        ]
        cases.extend(
            ["--crop-aspect", "1:1", "--focal", point]
            for point in ("1", "1,2,3", "0,-0.1", "1.1,1", "nan,0", "0,inf")
        )
        cases.append(["--focal", "0.5,0.5", "--fit", "12x12"])
        for args in cases:
            error = io.StringIO()
            with self.subTest(args=args), contextlib.redirect_stderr(error):
                with self.assertRaises(SystemExit) as exc:
                    image_treat.main([str(self.root), self.source.name, "--output", "bad.png", *args])
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("--focal" if "--focal" in args else "--crop-aspect", error.getvalue())
                if "--crop-aspect" not in args:
                    self.assertIn("--focal requires --crop-aspect", error.getvalue())
                self.assertEqual(list(self.images.iterdir()), [self.source])
