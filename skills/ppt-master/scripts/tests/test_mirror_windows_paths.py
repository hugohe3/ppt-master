#!/usr/bin/env python3
"""Regression tests for mirror asset paths, hyperlinks, and import authoring hashes.

Usage:
    cd skills/ppt-master/scripts && python3 -m unittest tests.test_mirror_windows_paths

Dependencies:
    Standard library and the script runtime dependencies.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import nturl2path
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import mirror_template_materialize as mirror  # noqa: E402
import pptx_template_import  # noqa: E402
from mirror_template_materialize import (  # noqa: E402
    MirrorMaterializationError,
    materialize_mirror_template,
)
from pptx_to_svg import convert_pptx_to_svg  # noqa: E402
from pptx_to_svg.converter import ConvertOptions  # noqa: E402
from resource_paths import resolve_external_image_reference  # noqa: E402
from svg_authoring_view import (  # noqa: E402
    AUTHORING_MANIFEST_NAME,
    SOURCE_REF_ATTRIBUTE,
    semantic_subtree_sha256,
)
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"


def _valid_png_bytes() -> bytes:
    """Build a minimal valid 1x1 RGB PNG using standard library only."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x33\x66\x99")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def _build_fixture_pptx(root: Path, *, with_soft_break: bool = True) -> Path:
    """Create a real PPTX with a bitmap, duplicate gradients, hyperlink, and a:br."""
    images_dir = root / "src_images"
    images_dir.mkdir(parents=True, exist_ok=True)
    (images_dir / "logo.png").write_bytes(_valid_png_bytes())

    svg_path = root / "01_slide.svg"
    svg_path.write_text(
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" width="1280" height="720">\n'
        "  <defs>\n"
        '    <linearGradient id="g1" x1="0%" y1="0%" x2="100%" y2="0%">\n'
        '      <stop offset="0%" stop-color="#1D4ED8"/>\n'
        '      <stop offset="100%" stop-color="#0EA5E9"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="g2" x1="0%" y1="0%" x2="100%" y2="0%">\n'
        '      <stop offset="0%" stop-color="#1D4ED8"/>\n'
        '      <stop offset="100%" stop-color="#0EA5E9"/>\n'
        "    </linearGradient>\n"
        "  </defs>\n"
        '  <rect x="0" y="0" width="1280" height="720" fill="#FFFFFF"/>\n'
        '  <rect id="card-1" x="80" y="80" width="240" height="120" fill="url(#g1)"/>\n'
        '  <rect id="card-2" x="360" y="80" width="240" height="120" fill="url(#g2)"/>\n'
        '  <image id="logo" href="src_images/logo.png" x="80" y="260" width="120" height="120"/>\n'
        '  <a href="x:open/slide">\n'
        '    <rect x="80" y="420" width="180" height="48" rx="8" fill="#1D4ED8"/>\n'
        "  </a>\n"
        "</svg>\n",
        encoding="utf-8",
    )

    pptx_path = root / "source.pptx"
    ok = create_pptx_with_native_svg(
        [svg_path],
        pptx_path,
        resource_root=root,
        pptx_structure="flat",
        verbose=False,
    )
    if not ok:
        raise RuntimeError("Failed to create fixture PPTX")

    if with_soft_break:
        # Inject an explicit <a:br/> inside the second gradient-filled shape so
        # defs deduplication rewrites its fill reference in authoring-svg.
        with zipfile.ZipFile(pptx_path, "r") as zin:
            entries = {name: zin.read(name) for name in zin.namelist()}
        slide_root = ET.fromstring(entries["ppt/slides/slide1.xml"])
        shapes = slide_root.findall(f".//{{{P_NS}}}sp")
        target_shape = None
        for shape in shapes:
            if shape.find(f".//{{{A_NS}}}gradFill") is not None:
                target_shape = shape
        if target_shape is None:
            raise RuntimeError("Expected gradient-filled shape in fixture PPTX")
        for old_body in list(target_shape.findall(f"{{{P_NS}}}txBody")):
            target_shape.remove(old_body)
        tx_body = ET.SubElement(target_shape, f"{{{P_NS}}}txBody")
        ET.SubElement(tx_body, f"{{{A_NS}}}bodyPr")
        ET.SubElement(tx_body, f"{{{A_NS}}}lstStyle")
        para = ET.SubElement(tx_body, f"{{{A_NS}}}p")
        run1 = ET.SubElement(para, f"{{{A_NS}}}r")
        ET.SubElement(run1, f"{{{A_NS}}}rPr", {"lang": "en-US", "sz": "1800"})
        t1 = ET.SubElement(run1, f"{{{A_NS}}}t")
        t1.text = "Line One"
        ET.SubElement(para, f"{{{A_NS}}}br")
        run2 = ET.SubElement(para, f"{{{A_NS}}}r")
        ET.SubElement(run2, f"{{{A_NS}}}rPr", {"lang": "en-US", "sz": "1800"})
        t2 = ET.SubElement(run2, f"{{{A_NS}}}t")
        t2.text = "Line Two"
        entries["ppt/slides/slide1.xml"] = ET.tostring(
            slide_root,
            encoding="utf-8",
            xml_declaration=True,
        )
        with zipfile.ZipFile(pptx_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for name, payload in entries.items():
                zout.writestr(name, payload)
    return pptx_path


def _assert_manifest_hashes_fresh(
    test_case: unittest.TestCase,
    authoring_dir: Path,
) -> None:
    manifest = json.loads(
        (authoring_dir / AUTHORING_MANIFEST_NAME).read_text(encoding="utf-8")
    )
    for entry in manifest["documents"]:
        svg_path = authoring_dir / entry["authoring"]
        actual_file = hashlib.sha256(svg_path.read_bytes()).hexdigest()
        test_case.assertEqual(
            entry["initial_authoring_sha256"],
            actual_file,
            f"Stale initial_authoring_sha256 for {entry['authoring']}",
        )
        parser = ET.XMLParser(
            target=ET.TreeBuilder(insert_comments=True, insert_pis=True),
        )
        root = ET.fromstring(svg_path.read_bytes(), parser=parser)
        source_refs = entry.get("source_refs", {})
        for elem in root.iter():
            ref = elem.get(SOURCE_REF_ATTRIBUTE)
            if ref and ref in source_refs:
                actual_sub = semantic_subtree_sha256(
                    elem,
                    ignored_attributes=frozenset({SOURCE_REF_ATTRIBUTE}),
                )
                test_case.assertEqual(
                    source_refs[ref]["initial_authoring_subtree_sha256"],
                    actual_sub,
                    f"Stale initial_authoring_subtree_sha256 for {entry['authoring']} {ref}",
                )


class MirrorAssetPathAndImportHashTests(unittest.TestCase):
    def test_import_materialize_and_check_with_hash_dir_link_and_defs_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "my#project 100% real"
            base.mkdir(parents=True)
            pptx_path = _build_fixture_pptx(base, with_soft_break=True)

            import_ws = base / "import_ws"
            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "pptx_template_import.py",
                        str(pptx_path),
                        "-o",
                        str(import_ws),
                        "--inheritance-mode",
                        "both",
                    ],
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                exit_code = pptx_template_import.main()
            self.assertEqual(exit_code, 0)

            # Verify extract_directory actually deduplicated the second gradient inside slide:3.
            authored_text = (import_ws / "authoring-svg" / "slide_01.svg").read_text(
                encoding="utf-8"
            )
            self.assertIn("url(#ggrad1)", authored_text)
            self.assertNotIn("url(#ggrad2)", authored_text)
            _assert_manifest_hashes_fresh(self, import_ws / "authoring-svg")
            _assert_manifest_hashes_fresh(self, import_ws / "authoring-svg-flat")

            template_ws = base / "template_ws"
            report = materialize_mirror_template(
                import_ws,
                template_ws,
                kind="deck",
            )
            self.assertEqual(report["packaged_asset_count"], 1)
            self.assertEqual(report["warnings"], [])
            self.assertEqual(report["restoration"]["fallback_refs"], 0)

            exec_manifest = json.loads(
                (template_ws / "templates" / "template_execution_manifest.json")
                .read_text(encoding="utf-8")
            )
            self.assertTrue(exec_manifest["source_geometry_unchanged"])

            slide_svg = template_ws / "templates" / "001_cover.svg"
            slide_root = ET.parse(slide_svg).getroot()

            # Single-letter URI scheme hyperlinks must survive materialization untouched.
            links = [
                elem.get("href")
                for elem in slide_root.iter(f"{{{SVG_NS}}}a")
            ]
            self.assertIn("x:open/slide", links)

            # Published image href must satisfy the shared resource contract and checker.
            images = list(slide_root.iter(f"{{{SVG_NS}}}image"))
            self.assertEqual(len(images), 1)
            image_href = images[0].get("href") or ""
            self.assertTrue(image_href.startswith("../images/"))
            self.assertNotIn("?", image_href)
            self.assertNotIn("#", image_href)
            self.assertIsNotNone(
                resolve_external_image_reference(
                    slide_svg.parent,
                    image_href,
                    project_root=template_ws,
                )
            )

            checker = SVGQualityChecker(template_mode=True)
            check_result = checker.check_file(slide_svg)
            self.assertEqual(check_result["errors"], [])

            # Subsequent external edit to an authoring SVG must still flip provenance to False.
            authoring_slide = import_ws / "authoring-svg" / "slide_01.svg"
            authoring_slide.write_text(
                authoring_slide.read_text(encoding="utf-8") + "<!-- edited -->\n",
                encoding="utf-8",
            )
            edited_template_ws = base / "template_ws_edited"
            materialize_mirror_template(import_ws, edited_template_ws, kind="deck")
            edited_manifest = json.loads(
                (edited_template_ws / "templates" / "template_execution_manifest.json")
                .read_text(encoding="utf-8")
            )
            self.assertFalse(edited_manifest["source_geometry_unchanged"])

    def test_roundtrip_import_refreshes_authoring_manifest_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pptx_path = _build_fixture_pptx(base, with_soft_break=True)
            roundtrip_ws = base / "roundtrip_ws"
            convert_pptx_to_svg(
                pptx_path,
                roundtrip_ws,
                ConvertOptions(
                    inheritance_mode="both",
                    roundtrip=True,
                ),
            )
            _assert_manifest_hashes_fresh(self, roundtrip_ws / "authoring-svg-flat")

    def test_image_query_fragment_and_special_filename_pass_checker_after_packaging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pptx_path = _build_fixture_pptx(base, with_soft_break=False)
            import_ws = base / "import_ws"
            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "pptx_template_import.py",
                        str(pptx_path),
                        "-o",
                        str(import_ws),
                        "--inheritance-mode",
                        "layered",
                    ],
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(pptx_template_import.main(), 0)

            # Rename imported image to contain '#' and append query/fragment to href.
            images = list((import_ws / "images").glob("*"))
            self.assertEqual(len(images), 1)
            special_image = images[0].with_name("a#b.png")
            images[0].rename(special_image)
            authoring_slide = import_ws / "authoring-svg" / "slide_01.svg"
            content = authoring_slide.read_text(encoding="utf-8")
            old_ref = f"../images/{images[0].name}"
            self.assertIn(old_ref, content)
            authoring_slide.write_text(
                content.replace(old_ref, "../images/a%23b.png?v=1#top"),
                encoding="utf-8",
            )

            template_ws = base / "template_ws"
            report = materialize_mirror_template(import_ws, template_ws, kind="deck")
            self.assertEqual(report["packaged_asset_count"], 1)

            slide_svg = template_ws / "templates" / "001_cover.svg"
            slide_root = ET.parse(slide_svg).getroot()
            image_elem = slide_root.find(f".//{{{SVG_NS}}}image")
            self.assertIsNotNone(image_elem)
            self.assertEqual(image_elem.get("href"), "../images/a%23b.png")
            self.assertEqual(
                resolve_external_image_reference(
                    slide_svg.parent,
                    image_elem.get("href") or "",
                    project_root=template_ws,
                ),
                (template_ws / "images" / "a#b.png").resolve(),
            )
            checker = SVGQualityChecker(template_mode=True)
            self.assertEqual(checker.check_file(slide_svg)["errors"], [])

    def test_mirror_asset_rewrites_leave_single_letter_authority_links_untouched(self) -> None:
        # The project hyperlink validator reserves single-letter prefixes followed
        # by a slash for drives. Test this spelling directly at the mirror boundary.
        root = ET.fromstring(f'<svg xmlns="{SVG_NS}"><a href="x://open/slide"/></svg>')
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            mirror._absolutize_local_hrefs(root, base)
            mirror._rewrite_packaged_assets(
                root, source_base=base, final_svg_path=base / "templates/01.svg",
                template_workspace=base, asset_sources={},
            )
        self.assertEqual(root[0].get("href"), "x://open/slide")

    def test_windows_drive_uri_and_non_local_boundaries_cross_platform(self) -> None:
        # Single-letter URI schemes and non-ASCII prefixes are never Windows drives.
        self.assertTrue(mirror._is_windows_drive_path("C:/Users/demo/images/logo.png"))
        self.assertTrue(mirror._is_windows_drive_path("D:\\work\\images\\logo.png"))
        self.assertFalse(mirror._is_windows_drive_path("x://open/slide"))
        self.assertFalse(mirror._is_windows_drive_path("中:/images/logo.png"))
        self.assertFalse(mirror._is_windows_drive_path("C:relative/logo.png"))
        self.assertFalse(mirror._is_windows_drive_path("file:///C:/Users/demo/logo.png"))
        self.assertFalse(mirror._is_windows_drive_path("https://example.com/logo.png"))

        # Exercise Windows file:///C:/, file://localhost/C:/, and UNC decoding on any OS.
        captured: list[str] = []

        class _FakePath:
            def __init__(self, raw: str) -> None:
                self.raw = raw
                captured.append(raw)

            def is_file(self) -> bool:
                return False

            def resolve(self) -> "_FakePath":
                return self

        with (
            patch.object(mirror.os, "name", "nt"),
            patch.object(mirror, "url2pathname", nturl2path.url2pathname),
            patch.object(mirror, "Path", _FakePath),
        ):
            self.assertEqual(
                mirror._local_asset_path("file:///C:/Users/my%23dir/logo.png", Path(".")).raw,
                "C:\\Users\\my#dir\\logo.png",
            )
            self.assertEqual(
                mirror._local_asset_path("file://localhost/C:/Users/demo/logo.png", Path(".")).raw,
                "C:\\Users\\demo\\logo.png",
            )
            self.assertEqual(
                mirror._local_asset_path("file://server/share/logo.png", Path(".")).raw,
                "\\\\server\\share\\logo.png",
            )
            self.assertEqual(
                mirror._local_asset_path("C:/Users/demo/logo.png?v=1#top", Path(".")).raw,
                "C:/Users/demo/logo.png",
            )
            self.assertIsNone(
                mirror._local_asset_path("x://open/slide", Path("."))
            )

        # On POSIX, remote file:// URIs and Windows drive paths must be rejected explicitly.
        with patch.object(mirror.os, "name", "posix"):
            with self.assertRaises(MirrorMaterializationError):
                mirror._local_asset_path("file://server/share/logo.png", Path("."))
            with self.assertRaises(MirrorMaterializationError):
                mirror._local_asset_path("C:/Users/demo/logo.png", Path("."))
