#!/usr/bin/env python3
"""Regress native playback across export, narration sync and video plans.

Usage:
    python3 -m unittest tests.test_animation_motion_contract

Dependencies:
    Standard project dependencies. Audio duration probes are mocked.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import wave
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import narration_sync  # noqa: E402
from pptx_animations import (  # noqa: E402
    PML_NS,
    create_sequence_timing_xml,
    describe_animation_effect,
    read_slide_animation_sequence,
    read_slide_click_dependencies,
    validate_pptx_animation_package,
)
from pptx_transitions import read_slide_transition_xml, validate_pptx_transition_package  # noqa: E402
from svg_to_pptx.animation_config import generate_morph_pairs, validate_animation_config  # noqa: E402
from svg_to_pptx.pptx_package import builder, cli  # noqa: E402
from video_motion_plan import build_video_motion_plan  # noqa: E402


def _wave(frames: int) -> bytes:
    data = io.BytesIO()
    with wave.open(data, "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", ""))
        stream.writeframes(b"\0\0" * frames)
    return data.getvalue()


class MotionContractTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "svg_output"
        self.source.mkdir()
        self.slide = self.source / "01.svg"
        self.slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en" '
            'data-pptx-page-role="content">'
            '<g id="alpha"><rect x="30" y="40" width="60" height="60" fill="#A0A0A0"/></g>'
            '<g id="beta"><rect x="130" y="40" width="60" height="60" fill="#B0B0B0"/></g>'
            '<g id="gamma"><rect x="230" y="40" width="60" height="60" fill="#C0C0C0"/></g>'
            '</svg>', encoding="utf-8",
        )
        self.audio = self.root / "audio"
        self.audio.mkdir()
        (self.audio / "01.wav").write_bytes(_wave(16000))
        (self.audio / "01.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
        self.config = self.root / "animations.json"

    def _export(self, name: str, *args: str, failed: bool = False) -> Path:
        path = self.root / f"{name}.pptx"
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log), \
                patch.object(cli, "probe_audio_duration", return_value=2), \
                patch.object(builder, "probe_audio_duration", return_value=2):
            code = cli.main([str(self.root), "-s", "svg_output", "-o", str(path), *args])
        self.log = log.getvalue()
        self.assertEqual(code, int(failed), self.log)
        return path

    def _sync(self, *args: str) -> dict:
        names = sorted(path.stem for path in self.source.glob("*.svg"))
        plan = {
            "version": 1, "srt_sha256": narration_sync._subtitle_fingerprint(names, self.audio),
            "narration_padding": 0.5, "slides": {name: {"groups": [{"id": "beta", "cue": 1}]} for name in names},
        }
        (self.root / "narration_timing.json").write_text(json.dumps(plan), encoding="utf-8")
        log = io.StringIO()
        with patch.object(narration_sync, "probe_audio_duration", return_value=2), \
                redirect_stdout(log), redirect_stderr(log):
            code = narration_sync.main(["animations", str(self.root), *args])
        self.assertEqual(code, 0, log.getvalue())
        return json.loads((self.root / "narration_animations.json").read_text(encoding="utf-8"))

    def test_fly_in_directions_match_native_start_coordinates(self) -> None:
        direction = describe_animation_effect("entrance_fly")["effect_options"]["direction"]
        self.assertIn("Origin side", direction["note"])
        for side in direction["values"]:
            with self.subTest(side=side):
                xml = create_sequence_timing_xml([dict(shape_id=2, delay_ms=0, effect="entrance_fly",
                                                       effect_options={"direction": side})])
                root = ET.fromstring(f'<p:sld xmlns:p="{PML_NS}">{xml}</p:sld>')
                coords = {a.findtext(".//{*}attrName"): [v.get("val") for v in a.findall(".//{*}strVal")]
                          for a in root.findall(".//{*}anim")}
                x = "0-#ppt_w/2" if "left" in side else "1+#ppt_w/2" if "right" in side else "#ppt_x"
                y = "0-#ppt_h/2" if "up" in side else "1+#ppt_h/2" if "down" in side else "#ppt_y"
                self.assertEqual(coords, {"ppt_x": [x, "#ppt_x"], "ppt_y": [y, "#ppt_y"]})

    def test_kiosk_advances_survive_disabling_motion(self) -> None:
        (self.source / "02.svg").write_bytes(self.slide.read_bytes())
        config = {
            "defaults": {"animation": {"effect": "entrance_fade"}, "transition": {"auto_advance": 4}},
            "slides": {"02": {"transition": {"effect": "push", "auto_advance": 5}}},
        }
        self.config.write_text(json.dumps(config), encoding="utf-8")
        with zipfile.ZipFile(self._export("base", "--kiosk", "--no-animations")) as deck:
            self.assertIsNotNone(ET.fromstring(deck.read("ppt/presProps.xml")).find(f".//{{{PML_NS}}}kiosk"))
            for number, advance in enumerate([4000, 5000], 1):
                slide = deck.read(f"ppt/slides/slide{number}.xml")
                timing = read_slide_transition_xml(slide)
                self.assertEqual(timing.advance_after_ms, advance)
                self.assertIsNone(timing.effect)
                self.assertFalse(read_slide_animation_sequence(slide).rows)
        self.config.write_text("{}", encoding="utf-8")
        self._export("no-nav", "--kiosk", "--no-animations")
        self.assertIn("no automatic advance or slide jump", self.log)
        self._export("zero", "--kiosk", "--no-animations", "--auto-advance", "0")
        self.assertNotIn("[KIOSK][WARNING]", self.log)

    def test_no_animations_still_reads_default_sidecar_for_advance_timings(self) -> None:
        for payload in ("{", "[]", '{"version": 2}'):
            with self.subTest(payload=payload):
                self.config.write_text(payload, encoding="utf-8")
                path = self._export("broken", "--no-animations", failed=True)
                self.assertIn("Failed to load animation config", self.log)
                self.assertFalse(path.exists())

    def test_sound_preflight_and_package_reject_empty_samples(self) -> None:
        config = {"defaults": {
            "animation": {"effect": "entrance_fade", "sound": "cue.wav"},
            "transition": {"sound": "cue.wav"},
        }}
        self.config.write_text(json.dumps(config), encoding="utf-8")
        cue = self.root / "cue.wav"
        for payload in (b"", b"RIFF\x04\0\0\0WAVE", _wave(0), _wave(2)[:-1]):
            with self.subTest(size=len(payload)):
                cue.write_bytes(payload)
                errors = validate_animation_config(self.root, config)
                self.assertEqual(len([error for error in errors if "invalid sound" in error]), 2, errors)
        cue.write_bytes(_wave(2))
        self.assertFalse(validate_animation_config(self.root, config))
        damaged = self.root / "bad.pptx"
        with zipfile.ZipFile(self._export("sound")) as source, zipfile.ZipFile(damaged, "w") as target:
            for part in source.namelist():
                target.writestr(part, _wave(0) if part.endswith(".wav") else source.read(part))
        for validate in (validate_pptx_animation_package, validate_pptx_transition_package):
            with self.subTest(validate=validate.__name__), self.assertRaisesRegex(ValueError, "sample data"):
                validate(damaged)

    def test_cued_sparse_sync_preserves_inherited_groups_and_order(self) -> None:
        config = {
            "defaults": {"animation": {"effect": "entrance_fade"}},
            "slides": {"01": {"groups": {"alpha": {"order": 10}, "gamma": {"order": 11}}}},
        }
        self.config.write_text(json.dumps(config), encoding="utf-8")
        groups = self._sync()["slides"]["01"]["groups"]
        self.assertEqual(set(groups), {"alpha", "beta", "gamma"})
        self.assertNotIn("order", groups["beta"])
        self.assertEqual(groups["beta"]["delay"], 0)
        with zipfile.ZipFile(self._export("sync", "--recorded-narration", "audio")) as deck:
            rows = read_slide_animation_sequence(deck.read("ppt/slides/slide1.xml")).rows
        self.assertEqual([row.offset_ms for row in rows], [0, 400, 1000])
        self.assertEqual([row.shape_id for row in rows], sorted(row.shape_id for row in rows))

    def test_generated_morph_chain_keeps_names_sound_and_trigger_in_native_export(self) -> None:
        page = self.slide.read_text(encoding="utf-8")
        for number in (2, 3):
            (self.source / f"0{number}.svg").write_text(
                page.replace('id="alpha"', f'id="hero-{number}"').replace('x="30"', f'x="{number * 30}"'),
                encoding="utf-8",
            )
        (self.root / "cue.wav").write_bytes(_wave(800))
        slide = {
            "transition": {"effect": "fade", "duration": 0.9, "sound": "cue.wav", "auto_advance": 4},
            "groups": {"beta": {"effects": [
                {"effect": "entrance_fade", "trigger": "with-previous", "sound": "cue.wav"},
                {"effect": "exit_fade", "trigger_shape": "hero-2"},
            ]}},
        }
        self.config.write_text(json.dumps({"slides": {"02": slide}}), encoding="utf-8")
        track = {"key": "hero", "endpoints": {"01": "alpha", "02": "hero-2", "03": "hero-3"}}
        generate_morph_pairs(self.root, [{"range": [1, 3], "ids": [track]}], apply=True)
        merged = json.loads(self.config.read_text(encoding="utf-8"))["slides"]["02"]
        self.assertEqual(merged["groups"], slide["groups"])
        with zipfile.ZipFile(self._export("paired")) as deck:
            for number in (1, 2, 3):
                xml = deck.read(f"ppt/slides/slide{number}.xml")
                matches = ET.fromstring(xml).findall(".//{*}cNvPr[@name='!!hero']")
                self.assertEqual(len(matches), 1)
                if number == 1:
                    continue
                transition = read_slide_transition_xml(xml)
                self.assertEqual(transition.effect, "morph")
                self.assertEqual(transition.effect_options["morph_by"], "object")
                if number == 2:
                    self.assertEqual((transition.duration_ms, transition.advance_after_ms), (900, 4000))
                    self.assertTrue(transition.sound_relationship_id)
                    rows = read_slide_animation_sequence(xml, require_supported_effects=True).rows
                    self.assertEqual([row.effect for row in rows], ["entrance_fade", "exit_fade"])
                    self.assertTrue(rows[0].sound_relationship_id)
                    self.assertEqual(rows[1].trigger_shape_id, int(matches[0].get("id")))

    def test_sync_excludes_static_morph_endpoints_from_automatic_entrances(self) -> None:
        page = self.slide.read_text(encoding="utf-8").replace('id="alpha"', 'id="footer"')
        self.slide.write_text(page, encoding="utf-8")
        (self.source / "02.svg").write_text(page, encoding="utf-8")
        for ext in ("srt", "wav"):
            (self.audio / f"02.{ext}").write_bytes((self.audio / f"01.{ext}").read_bytes())
        config = {
            "defaults": {"animation": {"effect": "entrance_fade"}},
            "slides": {"02": {
                "transition": {"effect": "morph"},
                "morph": {"from": "01", "pairs": {"k": {"from": "footer", "to": "footer"}}},
            }},
        }
        self.config.write_text(json.dumps(config), encoding="utf-8")
        derived = self._sync()
        with zipfile.ZipFile(self._export("morph", "--recorded-narration", "audio")) as deck:
            for number in (1, 2):
                groups = derived["slides"][f"{number:02}"]["groups"]
                self.assertNotIn("footer", groups)
                slide = deck.read(f"ppt/slides/slide{number}.xml")
                rows = read_slide_animation_sequence(slide).rows
                endpoint = ET.fromstring(slide).find(".//{*}cNvPr[@name='!!k']")
                self.assertIsNotNone(endpoint)
                self.assertEqual(len(rows), 2)
                self.assertNotIn(int(endpoint.get("id")), [row.shape_id for row in rows])
                # Beta still starts at the narration cue after its lead-in.
                self.assertEqual(rows[0].offset_ms, 400)

    def test_trigger_identity_does_not_grant_automatic_entrance(self) -> None:
        page = self.slide.read_text(encoding="utf-8").replace(
            'id="alpha"', 'id="control" data-pptx-role="decoration"')
        self.slide.write_text(page, encoding="utf-8")
        for mode in ("auto", "entrance_fade"):
            for explicit in (False, True):
                with self.subTest(mode=mode, explicit=explicit):
                    groups = {"beta": {"effect": "entrance_fade", "trigger_shape": "control"}}
                    if explicit:
                        groups["control"] = {"effect": "entrance_appear"}
                    config = {"slides": {"01": {"groups": groups}}}
                    self.config.write_text(json.dumps(config), encoding="utf-8")
                    with zipfile.ZipFile(self._export(f"trigger-{mode}-{explicit}", "-a", mode)) as deck:
                        slide = deck.read("ppt/slides/slide1.xml")
                    rows = read_slide_animation_sequence(slide).rows
                    control = ET.fromstring(slide).find(".//{*}cNvPr[@name='control']")
                    control_id = int(control.get("id"))
                    self.assertEqual([r.trigger_shape_id for r in rows if r.trigger_shape_id], [control_id])
                    self.assertEqual([r.effect for r in rows if r.shape_id == control_id],
                                     ["entrance_appear"] if explicit else [])
                    self.assertEqual(len(rows), 3 if explicit else 2)

    def test_recording_inherits_no_transition_and_kiosk(self) -> None:
        config = {"defaults": {"animation": {"effect": "entrance_fade"}}}
        self.config.write_text(json.dumps(config), encoding="utf-8")
        self._export("base", "-t", "none", "--kiosk", "--animation-duration", "0.1")
        handoff = ("--inherit-motion-from", "validation/base.report.json")
        groups = self._sync(*handoff)["slides"]["01"]["groups"]
        self.assertEqual(groups["beta"]["delay"], 0.7)
        with zipfile.ZipFile(self._export("sync", "--recorded-narration", "audio", *handoff)) as deck:
            self.assertIsNotNone(ET.fromstring(deck.read("ppt/presProps.xml")).find(f".//{{{PML_NS}}}kiosk"))
            slide = deck.read("ppt/slides/slide1.xml")
            self.assertEqual(read_slide_animation_sequence(slide).rows[1].offset_ms, 800)
            self.assertEqual(read_slide_transition_xml(slide).advance_after_ms, 3300)

    def test_recorded_narration_rejects_next_click_after_effects(self) -> None:
        for after_effect in ("hide-on-next-click", {"type": "dim", "color": "#333333"}, "hide"):
            with self.subTest(after_effect=after_effect):
                config = {"defaults": {"animation": {"effect": "entrance_fade", "after_effect": after_effect}}}
                self.config.write_text(json.dumps(config), encoding="utf-8")
                blocked = after_effect != "hide"
                with zipfile.ZipFile(self._export("live")) as deck:
                    slide = deck.read("ppt/slides/slide1.xml")
                    self.assertEqual(bool(read_slide_click_dependencies(slide)), blocked)
                self._export("record", "--recorded-narration", "audio",
                             "--animation-config", "animations.json", failed=blocked)
                if blocked:
                    self.assertIn("next-click after-effects", self.log)

    def test_flat_sync_counts_primitive_builds_without_creating_group_ids(self) -> None:
        self.slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<rect x="10" y="10" width="20" height="20" fill="#123456"/>'
            '<rect x="80" y="10" width="20" height="20" fill="#123456"/></svg>', encoding="utf-8",
        )
        self.config.write_text(json.dumps({"defaults": {"animation": {
            "effect": "entrance_fade", "trigger": "with-previous",
        }}}), encoding="utf-8")
        output = self.root / "derived.json"
        with patch.object(narration_sync, "probe_audio_duration", return_value=2):
            result = narration_sync.rebuild_animations(
                self.root, canonical_path=self.config, plan_path=self.root / "missing.json",
                subtitle_dir=self.audio, audio_dir=self.audio, output_path=output,
                narration_padding=0.5, force=False,
            )
        self.assertEqual((result.anchored_count, result.fallback_count), (0, 2))
        page = json.loads(output.read_text(encoding="utf-8"))["slides"]["01"]
        self.assertEqual(page["groups"], {})
        self.assertNotIn("trigger", page["animation"])

    def test_flat_recording_checks_only_actual_fallback_builds(self) -> None:
        self.config.write_text(json.dumps({"defaults": {"animation": {
            "effect": "entrance_fade", "after_effect": "hide-on-next-click",
        }}}), encoding="utf-8")
        for count, blocked in ((2, True), (9, False)):
            with self.subTest(count=count):
                body = "".join(
                    f'<rect id="r{i}" x="{40 * i}" y="40" width="20" height="20" fill="#123456"/>'
                    for i in range(count)
                )
                self.slide.write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{body}</svg>',
                    encoding="utf-8",
                )
                self._export(f"flat{count}", "--recorded-narration", "audio",
                             "--animation-config", "animations.json", failed=blocked)
                self.assertEqual("next-click after-effects" in self.log, blocked)

    def test_trigger_cycles_require_hidden_entrances(self) -> None:
        groups = {
            "alpha": {"effect": "entrance_fade", "trigger_shape": "beta"},
            "beta": {"effect": "entrance_appear", "trigger_shape": "alpha"},
        }
        config = {"slides": {"01": {"groups": groups}}}
        self.assertIn("entrance cycle", " ".join(validate_animation_config(self.root, config)))
        groups["alpha"]["effect"] = "emphasis_grow_shrink"
        self.assertFalse(validate_animation_config(self.root, config))
        groups["alpha"] = {"effects": [
            {"effect": "entrance_fade", "trigger_shape": "beta"},
            {"effect": "entrance_fade", "trigger_shape": "gamma"},
        ]}
        self.assertFalse(validate_animation_config(self.root, config))

    def test_recorded_budget_includes_transition_floor_and_padding(self) -> None:
        for transition in (0, 400, 1200):
            with self.subTest(transition=transition):
                args = ("--transition-duration", str(transition / 1000)) if transition else ("-t", "none")
                output = self._export("timing", "--recorded-narration", "audio", *args)
                starts, timeline = narration_sync._powerpoint_audio_starts(
                    narration_sync._read_powerpoint_timings(output, 1),
                )
                self.assertEqual(starts, [max(800, transition)])
                self.assertEqual(timeline, 2000 + max(800, transition) + 500)

    def test_video_plan_preserves_split_push_and_zero_advance(self) -> None:
        config = {"slides": {"01": {
            "transition": {"effect": "push", "effect_options": {"direction": "left"}, "auto_advance": 0},
            "groups": {"alpha": {"effect": "entrance_split", "effect_options": {"direction": "horizontal_out"}}},
        }}}
        self.config.write_text(json.dumps(config), encoding="utf-8")
        trace = self.root / "trace.json"
        self._export("video", "--conversion-trace", str(trace))
        slide = build_video_motion_plan(trace)["slides"][0]
        self.assertEqual(slide["transition"]["direction"], "left")
        self.assertEqual(slide["objects"][0]["video"]["mask_axis"], "horizontal")
        self.assertEqual(slide["duration_ms"], 0)
        self.assertEqual(slide["duration_source"], "recorded-advance")
