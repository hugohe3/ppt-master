#!/usr/bin/env python3
"""Exercise composable image treatments and derivative provenance through the CLI."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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


class _ImageTreatmentCase(unittest.TestCase):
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

    def _assert_rejected(self, source: str, output: str, message: str, *args: str) -> None:
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            code = image_treat.main([str(self.root), source, "--output", output, *args])
        self.assertEqual(code, 1)
        self.assertIn(message, error.getvalue())

    def _assert_invalid(self, *args: str) -> str:
        error = io.StringIO()
        with contextlib.redirect_stderr(error), self.assertRaises(SystemExit) as exc:
            image_treat.main([str(self.root), self.source.name, "--output", "bad.png", *args])
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(list(self.images.iterdir()), [self.source])
        return error.getvalue().splitlines()[-1]


class FocalCropTests(_ImageTreatmentCase):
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

    def test_local_derivatives_create_then_extend_a_manifest_without_web_metadata(self) -> None:
        manifest = self.images / "image_sources.json"
        with self._derive("soft.png", "--blur", "2", "--fit", "48x40"):
            pass
        first = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertIn("generated_at", first)
        self.assertNotIn("license_verification", first)
        self.assertEqual(first["items"], [{
            "filename": "soft.png", "derived_from": "photo.png", "width": 48, "height": 40,
            "treatments": [
                {"operation": "blur", "radius": 2},
                {"operation": "fit", "width": 48, "height": 40},
            ],
        }])

        self.source = self.images / "ai.png"
        self.photo.save(self.source)
        with self._derive("gray.jpg", "--grayscale"):
            pass
        updated = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(updated["items"], [*first["items"], {
            "filename": "gray.jpg", "derived_from": "ai.png", "width": 96, "height": 80,
            "treatments": [{"operation": "grayscale"}],
        }])

    def _reject(self, source: str, output: str, message: str) -> None:
        self._assert_rejected(source, output, message, "--grayscale")

    def test_reject_chains_and_case_conflicts_without_changing_the_manifest(self) -> None:
        with self._derive("first.png", "--blur", "2"):
            pass
        manifest = self.images / "image_sources.json"
        before = manifest.read_bytes()
        self._reject("first.png", "second.png", "already a derivative")
        self._reject("photo.png", "FIRST.PNG", "output already exists")
        (self.images / "first.png").rename(self.images / "moved.png")
        self._reject("photo.png", "FIRST.PNG", "already has an image_sources.json record")
        self.assertEqual(before, manifest.read_bytes())
        self.assertFalse((self.images / "second.png").exists())
        self.assertFalse((self.images / "FIRST.PNG").exists())

    def test_manifest_symlink_is_rejected_even_when_dangling(self) -> None:
        target = self.root / "elsewhere.json"
        (self.images / "image_sources.json").symlink_to(target)
        self._reject("photo.png", "gray.png", "must not be a symlink")
        self.assertFalse(target.exists())
        self.assertFalse((self.images / "gray.png").exists())

    def test_atomic_manifest_failure_rolls_back_first_derivative(self) -> None:
        with patch("image_search.os.replace", side_effect=OSError("write failed")):
            self._reject("photo.png", "gray.png", "output was rolled back")
        self.assertFalse((self.images / "image_sources.json").exists())
        self.assertFalse((self.images / "gray.png").exists())
        self.assertFalse(list(self.images.glob("*.tmp*")))

    def test_record_added_during_processing_is_never_replaced(self) -> None:
        manifest = self.images / "image_sources.json"
        concurrent = {"items": [{"filename": "gray.png", "author": "Other"}]}
        apply = image_treat._apply_treatments

        def add_record(*args):
            manifest.write_text(json.dumps(concurrent), encoding="utf-8")
            return apply(*args)

        with patch.object(image_treat, "_apply_treatments", side_effect=add_record):
            self._reject("photo.png", "gray.png", "already has an image_sources.json record")
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), concurrent)
        self.assertFalse((self.images / "gray.png").exists())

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
            with self.subTest(args=args):
                error = self._assert_invalid(*args)
                self.assertIn("--focal" if "--focal" in args else "--crop-aspect", error)
                if "--crop-aspect" not in args:
                    self.assertIn("--focal requires --crop-aspect", error)


class EditorialTreatmentTests(_ImageTreatmentCase):
    def _reject_without_writes(self, output: str, message: str, *args: str) -> None:
        self._assert_rejected(self.source.name, output, message, *args)
        self.assertEqual(list(self.images.iterdir()), [self.source])

    def test_each_edge_has_a_solid_plateau_smoothstep_and_untouched_interior(self) -> None:
        Image.new("RGB", (9, 9), "white").save(self.source)
        for side in ("LEFT", "right", "Top", "bottom"):
            spec = f"{side}:#000000:0.25-0.75"
            with self.subTest(side=side), self._derive(f"{side}.png", "--edge-fade", spec) as result:
                points = [(i, 4) if side in ("LEFT", "right") else (4, i) for i in range(9)]
                if side in ("right", "bottom"):
                    points.reverse()
                # At t=1/4 the source contributes 5/32, not a linear quarter.
                self.assertEqual([result.getpixel(p)[0] for p in points],
                                 [0, 0, 0, 40, 127, 215, 255, 255, 255])

    def test_repeated_color_fades_composite_in_order_over_partial_alpha(self) -> None:
        Image.new("RGBA", (5, 5), (255, 255, 255, 128)).save(self.source)
        with self._derive(
            "blend.png", "--edge-fade", "left:#FF0000:1", "--edge-fade", "bottom:#0000FF:0-1",
        ) as result:
            self.assertEqual(result.getpixel((0, 0)), (255, 0, 0, 255))
            self.assertEqual(result.getpixel((4, 0)), (255, 255, 255, 128))
            self.assertEqual(result.getpixel((0, 4)), (0, 0, 255, 255))
            self.assertEqual(result.getpixel((0, 2)), (127, 0, 128, 255))
            self.assertEqual(result.getpixel((2, 2)), (109, 36, 182, 224))

    def test_unused_png_transparency_key_cannot_make_the_fade_color_transparent(self) -> None:
        Image.new("RGB", (4, 1), (120, 30, 0)).save(self.source, transparency=(1, 2, 3))
        args = ("--edge-fade", "left:#010203:1")
        with self._derive("opaque.png", *args) as result:
            self.assertEqual(result.convert("RGBA").getpixel((0, 0)), (1, 2, 3, 255))
        with self._derive("opaque.jpg", *args) as result:
            self.assertEqual(result.format, "JPEG")

    def test_transparent_fade_multiplies_existing_alpha_without_changing_rgb(self) -> None:
        Image.new("RGBA", (9, 3), (40, 80, 120, 192)).save(self.source)
        with self._derive("fade.png", "--edge-fade", "right:transparent:0.5") as result:
            self.assertEqual(result.convert("RGB").getextrema(), ((40, 40), (80, 80), (120, 120)))
            self.assertEqual([result.getpixel((x, 1))[3] for x in range(9)],
                             [192, 192, 192, 192, 192, 162, 96, 30, 0])

    def test_new_transparency_refuses_jpeg_without_leaving_files(self) -> None:
        for flag, spec in (("--edge-fade", "bottom:transparent:0.4"),
                           ("--canvas-extend", "16:9:transparent")):
            with self.subTest(flag=flag):
                self._reject_without_writes("bad.jpg", "JPEG output cannot hold", flag, spec)

    def test_vignette_darkens_elliptically_and_preserves_coverage(self) -> None:
        photo = Image.new("RGBA", (21, 11), (200, 120, 80, 97))
        photo.save(self.source)
        with self._derive("shaded.png", "--vignette", "0.5") as result:
            for point in ((0, 0), (0, 10), (20, 0), (20, 10)):
                self.assertEqual(result.getpixel(point), (100, 60, 40, 97))
            for point in ((10, 5), (15, 5), (10, 3)):
                self.assertEqual(result.getpixel(point), photo.getpixel(point))
            self.assertEqual(result.getpixel((0, 5)), result.getpixel((10, 0)))
            self.assertEqual(result.getpixel((0, 5))[0], 147)
            self.assertEqual(result.getchannel("A").getextrema(), (97, 97))
        with self._derive("black.png", "--vignette", "1") as result:
            self.assertEqual(result.getpixel((20, 10)), (0, 0, 0, 97))

    def test_warmth_shifts_midtones_in_both_directions_and_keeps_endpoints(self) -> None:
        photo = Image.new("RGBA", (3, 1))
        photo.putdata([(0, 0, 0, 25), (128, 128, 128, 150), (255, 255, 255, 255)])
        photo.save(self.source)
        for delta in ("+1", "-1"):
            with self.subTest(delta=delta), self._derive(f"tone{delta}.png", "--warmth", delta) as result:
                self.assertEqual(result.getpixel((0, 0)), photo.getpixel((0, 0)))
                self.assertEqual(result.getpixel((2, 0)), photo.getpixel((2, 0)))
                red, green, blue, alpha = result.getpixel((1, 0))
                self.assertEqual((green, alpha), (128, 150))
                self.assertGreater((red - green) * int(delta), 0)
                self.assertGreater((green - blue) * int(delta), 0)

    def test_tint_blends_only_rgb_and_zero_warmth_is_an_identity(self) -> None:
        for args in ((), ("--warmth", "0"), ("--brightness", "1", "--blur", "0", "--warmth", "0")):
            with self.subTest(args=args):
                self._reject_without_writes("noop.png", "at least one effective treatment", *args)
        Image.new("RGBA", (4, 2), (200, 20, 40, 77)).save(self.source)
        with self._derive("tinted.png", "--warmth", "0", "--tint", "#0a64c8:0.5") as result:
            self.assertEqual(result.getpixel((1, 1)), (105, 60, 120, 77))
        item = json.loads((self.images / "image_sources.json").read_text(encoding="utf-8"))["items"][0]
        self.assertEqual(item["treatments"], [{"operation": "tint", "color": "#0A64C8", "strength": 0.5}])
        with self._derive("solid.png", "--tint", "#123456:1", "--warmth", "0.5") as result:
            self.assertEqual(result.getpixel((0, 1)), (18, 52, 86, 77))

    def test_ratio_extension_uses_smallest_exact_canvas_and_keeps_every_pixel(self) -> None:
        for ratio, size in (("16:9", (144, 81)), ("2.35:1", (188, 80)), ("1:2", (96, 192))):
            spec = f"{ratio}:#161614"
            with self.subTest(ratio=ratio), self._derive(f"wide{size[0]}.png", "--canvas-extend", spec) as canvas:
                expected = Image.new("RGB", size, "#161614")
                expected.paste(self.photo, ((size[0] - 96) // 2, (size[1] - 80) // 2))
                self._assert_pixels(canvas, expected)

    def test_pixel_canvas_aligns_without_upscaling(self) -> None:
        offsets = {"left": (0, 10), "right": (24, 10), "top": (12, 0), "bottom": (12, 20), "center": (12, 10)}
        for align, offset in offsets.items():
            spec = f"120x100:transparent:{align}"
            with self.subTest(align=align), self._derive(f"{align}.png", "--canvas-extend", spec) as result:
                expected = Image.new("RGBA", (120, 100))
                expected.paste(self.photo, offset)
                self._assert_pixels(result, expected)

    def test_pixel_canvas_shrinks_premultiplied_color_and_composites_once(self) -> None:
        self.photo.putalpha(self.photo.getchannel("G"))
        self.photo.save(self.source)
        resized = self.photo.convert("RGBa").resize((48, 40), Image.Resampling.LANCZOS).convert("RGBA")
        for index, color in enumerate(("transparent", "#ABCDEF")):
            spec = f"60x40:{color}:right"
            with self.subTest(color=color), self._derive(f"fit{index}.png", "--canvas-extend", spec) as result:
                expected = Image.new("RGBA", (60, 40), 0 if color == "transparent" else color)
                expected.alpha_composite(resized, (12, 0))
                self._assert_pixels(result, expected)
        with self._derive("opaque.jpg", "--canvas-extend", "60x40:#ABCDEF") as result:
            self.assertEqual(result.format, "JPEG")

    def test_color_fade_hides_canvas_seam_and_survives_second_edge(self) -> None:
        Image.new("RGB", (96, 80), "white").save(self.source)
        with self._derive(
            "seam.png", "--edge-fade", "left:#161614:0.4125-0.75",
            "--canvas-extend", "161x80:#161614:right", "--edge-fade", "bottom:#161614:0.5",
        ) as result:
            # The source starts at x=65. The solid part of the fade includes x=66.
            for x in (0, 64, 65, 66):
                for y in (0, 60, 79):
                    self.assertEqual(result.getpixel((x, y)), (22, 22, 20))
            ramp = [result.getpixel((x, 0))[0] for x in range(66, 121)]
            self.assertEqual(ramp, sorted(ramp))
            self.assertEqual(ramp[-1], 255)
            self.assertLess(result.getpixel((93, 60))[0], ramp[27])
            self.assertEqual(result.getpixel((160, 79)), (22, 22, 20))

    def test_invalid_specs_and_incompatible_tones_fail_before_writing(self) -> None:
        invalid = {
            "--edge-fade": (
                "left", "left:#123456", "middle:#123456:1", "top:FFFFFF:1", "top:#XYZ123:1",
                "top:red:1", "top:transparent:0", "right:transparent:1.1", "top:transparent:-0.1",
                "top:transparent:0.6-0.6", "top:transparent:0.6-0.5", "top:transparent:0-1.1",
                "top:transparent:0-0.1-1", "top:transparent:0-", "left:transparent:nan", "top:#123456:1:",
            ),
            "--vignette": ("0", "-0.1", "1.1", "nan", "inf"),
            "--warmth": ("-1.1", "1.1", "nan", "inf"),
            "--tint": ("#1:1", "00FF00:1", "transparent:1", "#112233", "#112233:0", "#112233:-1",
                       "#112233:1.01", "#112233:nan", "#112233:1:1"),
            "--canvas-extend": (
                "0x1:#FFFFFF", "1x0:transparent", "1.5x2:#FFFFFF", "1:0:transparent", "0:1:#123456",
                "nan:1:#FFFFFF", "16:9", "16x9", "16:9:FFFFFF", "16:9:red", "16:9:#123456:",
                "16x9:transparent:diagonal", "16:9:transparent:left:right",
            ),
        }
        cases = [(flag, spec) for flag, specs in invalid.items() for spec in specs]
        cases.append(("--edge-fade", "top:transparent:1", "--edge-fade", "bad"))
        for color in (("--warmth", "-0.2"), ("--tint", "#000000:1")):
            for tone in (("--grayscale",), ("--duotone", "000000", "ffffff")):
                cases.append(color + tone)
        for args in cases:
            with self.subTest(args=args):
                self.assertIn(args[0], self._assert_invalid(*args))
        with patch.object(Image, "MAX_IMAGE_PIXELS", 10000):
            self._reject_without_writes("bad.png", "pixel limit", "--canvas-extend", "101:102:#112233")

    def test_manifest_tracks_all_operations_in_execution_order_and_final_size(self) -> None:
        with self._derive(
            "cover.png", "--fit", "80x45", "--edge-fade", "Left:#161614:0.35-0.68",
            "--vignette", "0.25", "--canvas-extend", "16:9:#161614:right", "--blur", "2",
            "--desaturate", "0.1", "--edge-fade", "bottom:transparent:0.5", "--tint", "#14213D:0.18",
            "--warmth", "+0.15", "--contrast", "1.1", "--brightness", "0.9", "--crop-aspect", "1:1",
        ) as result:
            self.assertEqual(result.size, (80, 45))
            self.assertEqual(result.getchannel("A").getextrema(), (0, 255))
        item = json.loads((self.images / "image_sources.json").read_text(encoding="utf-8"))["items"][0]
        self.assertEqual(item["derived_from"], "photo.png")
        self.assertEqual((item["width"], item["height"]), (80, 45))
        self.assertEqual(item["treatments"], [
            {"operation": "crop_aspect", "aspect": "1:1", "focal": [0.5, 0.5]},
            {"operation": "brightness", "factor": 0.9},
            {"operation": "contrast", "factor": 1.1},
            {"operation": "warmth", "delta": 0.15},
            {"operation": "tint", "color": "#14213D", "strength": 0.18},
            {"operation": "desaturate", "amount": 0.1},
            {"operation": "blur", "radius": 2},
            {"operation": "canvas_extend", "aspect": "16:9", "background": "#161614", "align": "right"},
            {"operation": "edge_fade", "side": "left", "target": "#161614", "start": 0.35, "end": 0.68},
            {"operation": "edge_fade", "side": "bottom", "target": "transparent", "start": 0, "end": 0.5},
            {"operation": "vignette", "strength": 0.25},
            {"operation": "fit", "width": 80, "height": 45},
        ])

    def test_checker_allows_extension_and_fade_but_not_crop_on_no_crop_parent(self) -> None:
        from svg_quality.cli import main as check_main

        (self.root / "design_spec.md").write_text(
            "<!-- ppt-master-schema: design-spec/v1 -->\n## VIII. Image Resource List\n"
            "| Filename | Type | Acquire Via | Status | Crop Policy | Reference |\n"
            "|---|---|---|---|---|---|\n| photo.png | Photo | user | Existing | no-crop | Original |\n"
            "## IX. Content Outline\n### Slide 01\n- Audience move: Look\n- Relationships: none\n",
            encoding="utf-8",
        )
        (self.root / "spec_lock.md").write_text(
            "<!-- ppt-master-schema: spec-lock/v1 -->\n## canvas\n- viewBox: 0 0 1280 720\n"
            "## communication\n- audience: Readers\n- objective: Look\n- core_message: Photo\n"
            "## pptx_structure\n- mode: flat\n## typography\n- title: 40\n- body: 20\n"
            "- font_family: Arial\n## colors\n- accent: #112233\n"
            "## images\n- photo: images/photo.png | source=user | crop=no-crop\n",
            encoding="utf-8",
        )
        page = self.root / "svg_output" / "01.svg"
        page.parent.mkdir()
        for code, crop in ((0, ()), (1, ("--crop-aspect", "1:1"))):
            output = f"derived{code}.png"
            with self._derive(
                output, *crop, "--canvas-extend", "16:9:#161614:right", "--edge-fade", "left:#161614:0.5",
                "--warmth", "0.2", "--tint", "#14213D:0.1", "--vignette", "0.25",
            ):
                pass
            page.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
                'data-pptx-page-role="cover"><g id="photo" data-pptx-bounds="50 50 160 90">'
                f'<image x="50" y="50" width="160" height="90" href="../images/{output}" '
                'preserveAspectRatio="xMidYMid meet"/></g></svg>',
                encoding="utf-8",
            )
            argv = ["svg_quality_checker.py", str(self.root), "--stage", "final", "--json"]
            log = io.StringIO()
            with patch.object(sys, "argv", argv), contextlib.redirect_stdout(log), self.assertRaises(SystemExit) as exc:
                check_main()
            self.assertEqual(exc.exception.code, code, log.getvalue())
            report = self.root / "validation" / "svg_quality_report.json"
            issues = json.loads(report.read_text(encoding="utf-8"))["project_issues"]["illustration"]
            self.assertEqual([i["kind"] for i in issues], ["planned_image_no_crop_violation"] if crop else [])

    def test_cutout_options_require_explicit_cutout_even_at_default_tolerance(self) -> None:
        for flags in (
            ("--cutout-bg", "#FFFFFF"), ("--cutout-tolerance", "24"),
            ("--cutout-tolerance", "12"), ("--cutout-holes",), ("--cutout-trim",),
        ):
            with self.subTest(flags=flags):
                message = self._assert_invalid("--grayscale", *flags)
                self.assertIn(flags[0], message)
                self.assertIn("require --cutout", message)

    def test_cutout_extracts_studio_subject_and_rejects_cluttered_scene(self) -> None:
        from PIL import ImageDraw

        # 1. Clean studio sweep with dark subject succeeds and writes provenance + transparent PNG.
        studio = Image.new("RGB", (320, 260))
        px = studio.load()
        for y in range(260):
            for x in range(320):
                v = int(244 - 12 * (x / 320) - 8 * (y / 260))
                px[x, y] = (v, v - 1, v - 2)
        draw = ImageDraw.Draw(studio)
        draw.rounded_rectangle([90, 50, 230, 210], radius=24, fill="#1E2B3C")
        draw.ellipse([130, 90, 190, 150], fill="#E06438")
        studio.save(self.images / "product.jpg", quality=92)

        code = image_treat.main([
            str(self.images.parent), "product.jpg", "--output", "product_cutout.png",
            "--cutout", "studio", "--cutout-trim",
        ])
        self.assertEqual(code, 0)
        cutout_path = self.images / "product_cutout.png"
        self.assertTrue(cutout_path.is_file())
        with Image.open(cutout_path) as out:
            self.assertEqual(out.mode, "RGBA")
            self.assertLess(out.size[0], 200)
            self.assertLess(out.size[1], 210)
            # Corners are transparent, center subject is opaque.
            self.assertEqual(out.getpixel((0, 0))[3], 0)
            self.assertEqual(out.getpixel((out.size[0] // 2, out.size[1] // 2))[3], 255)
        manifest = json.loads((self.images / "image_sources.json").read_text(encoding="utf-8"))
        rec = next(item for item in manifest["items"] if item["filename"] == "product_cutout.png")
        self.assertEqual(rec["derived_from"], "product.jpg")
        self.assertEqual(rec["treatments"][0]["operation"], "cutout")

        # 2. Cluttered multi-texture border fails closed without writing output.
        cluttered = Image.new("RGB", (320, 240))
        cpx = cluttered.load()
        for y in range(240):
            for x in range(320):
                cpx[x, y] = ((x * 7) % 255, (y * 11) % 255, ((x + y) * 5) % 255)
        cluttered.save(self.images / "busy.jpg", quality=92)
        code = image_treat.main([
            str(self.images.parent), "busy.jpg", "--output", "busy_cutout.png", "--cutout", "studio",
        ])
        self.assertNotEqual(code, 0)
        self.assertFalse((self.images / "busy_cutout.png").exists())
