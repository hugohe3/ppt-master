#!/usr/bin/env python3
"""
PPT Master - Project Command Reference Tests

Check stage filtering, CLI examples and project receipt compatibility.

Usage:
    python3 -m unittest tests.test_project_manager_commands

Examples:
    python3 -m unittest tests.test_project_manager_commands.ProjectCommandsTests

Dependencies:
    Same as the project, diagram, image search and animation CLIs.
"""

from __future__ import annotations

import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
# Discovery may otherwise import svg_to_pptx/animation_config.py as the CLI.
if not sys.path or sys.path[0] != str(SCRIPTS_DIR):
    sys.path.insert(0, str(SCRIPTS_DIR))

import animation_config  # noqa: E402
import data_visual_svg  # noqa: E402
import diagram_fragment_svg  # noqa: E402
import image_search  # noqa: E402
import pptx_delivery_check  # noqa: E402
import project_manager  # noqa: E402
import svg_components  # noqa: E402


class ProjectCommandsTests(unittest.TestCase):
    def test_marketplace_install_command_resolves_from_plugin_root(self) -> None:
        repo = SCRIPTS_DIR.parents[2]
        manifest = json.loads((repo / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        plugin = next(item for item in manifest["plugins"] if item["name"] == "ppt-master")
        command = shlex.split(plugin["description"].split("`")[1])
        self.assertEqual(command[:-1], ["python3", "-m", "pip", "install", "-r"])
        requirements = repo / plugin["source"]["path"] / command[-1]
        self.assertEqual(requirements, SCRIPTS_DIR.parent / "requirements.txt")
        self.assertTrue(requirements.is_file())

    def _run(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = project_manager.main(list(map(str, args)))
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        return out.getvalue()

    def test_stages_partition_the_compact_read_only_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "deck's #1 $demo"
            project.mkdir()
            relative = os.path.relpath(project)
            output = self._run("next-commands", relative)
            self.assertLessEqual(len(output.splitlines()), 15)
            self.assertEqual(output, self._run("next-commands", project, "--stage", "all"))
            stages = {
                "strategy": {"project_manager.py"},
                "assets": {"image_search.py"},
                "author": {"svg_editor/server.py", "data_visual_svg.py", "diagram_fragment_svg.py",
                           "svg_components.py", "svg_quality_checker.py"},
                "finalize": {"animation_config.py", "project_manager.py", "finalize_svg.py",
                             "svg_to_pptx.py", "pptx_delivery_check.py"},
            }
            parts = []
            for stage, scripts in stages.items():
                part = self._run("next-commands", relative, "--stage", stage)
                parts.append(part)
                commands = [shlex.split(line, comments=True) for line in part.splitlines()]
                self.assertEqual({Path(argv[1]) for argv in commands}, {SCRIPTS_DIR / name for name in scripts})
            self.assertEqual("".join(parts), output)
            self.assertEqual(list(project.iterdir()), [])

    def test_examples_match_tool_parsers_and_resolve_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="project space ") as tmp:
            root = Path(tmp).resolve().as_posix()
            output = self._run("next-commands", tmp)
            self.assertIn("--stage early", output)
            self.assertIn("list-groups", output)
            self.assertIn("Quick Mode adds --quick-generate", output)
            self.assertIn("preferred for Quick and Guided Mode", output)
            self.assertLess(output.index(" quick-verify "), output.index("finalize_svg.py"))
            commands = [shlex.split(line, comments=True) for line in output.splitlines()]
            self.assertEqual([Path(argv[1]).name for argv in commands[-2:]],
                             ["svg_to_pptx.py", "pptx_delivery_check.py"])
            delivery = pptx_delivery_check.build_parser().parse_args(commands[-1][2:])
            self.assertEqual(delivery.pptx, "<printed_output.pptx>")
            self.assertTrue(delivery.json)
            self.assertIsNone(delivery.pdf)
            examples = {(Path(script).name, args[0]) for _, script, *args in commands}
            self.assertTrue({
                ("data_visual_svg.py", "batch"), ("diagram_fragment_svg.py", "batch"),
                ("data_visual_svg.py", "verify"), ("image_search.py", "--promote-batch"),
                ("svg_components.py", "expand"), ("animation_config.py", "scaffold"),
            } <= examples)
            args = [argv[2:] for argv in commands if Path(argv[1]).name == "project_manager.py"]
            parsed = [project_manager.build_parser().parse_args(argv) for argv in args]
            self.assertEqual([item.command for item in parsed], ["compile-lock", "validate", "quick-verify"])
            verify, = [item for item in parsed if item.command == "quick-verify"]
            self.assertEqual(verify.mode, "auto")
            self.assertTrue(verify.json)
            self.assertIn("--publish-draft", output)
            self.assertTrue(all(Path(item.project_path) == Path(root) for item in parsed))
            for _, script, *argv in commands:
                name = Path(script).name
                if name == "image_search.py":
                    search = image_search.build_parser().parse_args(argv)
                    self.assertEqual(search.batch, f"{root}/images/image_queries.json")
                    self.assertEqual(search.output, f"{root}/images")
                    if not search.save_candidates:
                        self.assertEqual(search.promote_batch, "-")
                elif name == "animation_config.py":
                    motion = animation_config.build_parser().parse_args(argv)
                    self.assertEqual(motion.project_path, root)
                    if motion.command == "scaffold":
                        self.assertTrue(motion.auto_plan)
                elif name == "svg_components.py":
                    self.assertEqual(svg_components.build_parser().parse_args(argv).path, Path(root))
                elif name in {"data_visual_svg.py", "diagram_fragment_svg.py"}:
                    if name == "diagram_fragment_svg.py":
                        diagram_fragment_svg.build_parser().parse_args(argv)
                    elif argv[0] == "verify":
                        self.assertEqual(argv, ["verify", root, "--json"])
                        continue
                    else:
                        chart = dict(
                            key="sales", type="column_chart", categories=["A", "B"],
                            series=[dict(name="Sales", values=[3, 4])],
                            frame=dict(x=40, y=40, width=680, height=360),
                        )
                        receipt = io.StringIO()
                        with patch("sys.stdin", io.StringIO(json.dumps([chart]))), redirect_stdout(receipt):
                            self.assertEqual(data_visual_svg.main(argv), 0)
                        self.assertEqual(json.loads(receipt.getvalue())["ok"], 1)
                    self.assertEqual(argv, ["batch", "--input", "-", "--check-only"])
                elif name == "server.py" and Path(script).parent.name == "svg_editor":
                    from svg_editor import server as editor_server

                    parsed_editor = editor_server.build_parser().parse_args(argv)
                    self.assertEqual(parsed_editor.project_dir, root)
                    self.assertTrue(parsed_editor.live)
                    self.assertTrue(parsed_editor.daemon)
                elif name == "svg_quality_checker.py":
                    self.assertEqual(argv, [root, "--canonical-authoring", "--stage", "final", "--receipt", "json"])
                elif name in {"svg_to_pptx.py", "finalize_svg.py"}:
                    self.assertEqual(argv, [root])

    def test_init_and_validate_append_hints_without_changing_json_or_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo_20261218"
            init = self._run("init", project.name, "--dir", tmp)
            self.assertIn(f"[OK] Project initialized: {project}\nNext:\n", init)
            self.assertIn("In Guided Mode, save design_spec.md", init)
            self.assertIn("3. Generate SVG files into svg_output/\nNext commands:", init)
            self.assertTrue(init.rstrip().endswith("--stage strategy"))
            valid = self._run("validate", project)
            self.assertIn("[OK] Project structure is valid, with warnings.\nNext commands:", valid)
            self.assertIn("next-commands", valid.splitlines()[-1])
            quick_project = Path(tmp) / "quick_20261218"
            quick = self._run("init", quick_project.name, "--dir", tmp, "--quick-generate")
            self.assertIn("2. Run quick-verify to check and stage the Quick Mode draft\nNext commands:", quick)
            self.assertTrue(quick.rstrip().endswith("--stage author"))
            for path, profile in ((project, "default"), (quick_project, "quick")):
                log = (path / "validation/workflow.log").read_text(encoding="utf-8")
                self.assertIn(f"profile={profile};", log)
            invalid = self._run("validate", tmp, expected=1)
            self.assertIn("[ERROR] Project structure is invalid.\nNext commands:", invalid)
            report = json.loads(self._run("page-context-report", project))
            self.assertEqual(report["project"], project.name)

            # Optional capability advisories (e.g. missing flask) surface on init stderr without blocking.
            import preflight

            advisory_report = preflight.PreflightReport(
                profile="quick",
                python_executable=sys.executable,
                python_version="3.14.0",
                advisory=[
                    preflight.DependencyIssue(
                        package="flask",
                        required_version=">=3.0.0",
                        installed_version=None,
                        reason="module 'flask' not installed",
                        required_by=("quick",),
                        note="Live Preview, Confirm UI, and Spec Review servers",
                    )
                ],
            )
            adv_out, adv_err = io.StringIO(), io.StringIO()
            with patch.object(preflight, "check_environment", return_value=advisory_report), \
                    redirect_stdout(adv_out), redirect_stderr(adv_err):
                rc = project_manager.main(["init", "advisory_demo", "--dir", tmp, "--quick-generate"])
            self.assertEqual(rc, 0, adv_out.getvalue() + adv_err.getvalue())
            self.assertIn("Optional capability unavailable: flask", adv_err.getvalue())

    def test_verify_alias_and_mode_flags_are_in_executable_arguments(self) -> None:
        with tempfile.TemporaryDirectory(prefix="deck's #1 ") as tmp:
            quick = Path(tmp) / "quick_20261218"
            guided = Path(tmp) / "guided_20261218"
            self._run("init", quick.name, "--dir", tmp, "--quick-generate")
            self._run("init", guided.name, "--dir", tmp)

            def check_commands(project, is_quick):
                finalize = self._run("next-commands", project, "--stage", "finalize")
                self.assertEqual(self._run("next-commands", project, "--stage", "verify"), finalize)
                self.assertEqual("finalize_svg.py" in finalize, not is_quick)
                self.assertEqual("manual Quick Mode export" in finalize, is_quick)
                output = self._run("next-commands", project, "--stage", "author") + finalize
                commands = [shlex.split(line, comments=True) for line in output.splitlines()]
                for script in ("svg_quality_checker.py", "svg_to_pptx.py"):
                    argv, = [row[2:] for row in commands if Path(row[1]).name == script]
                    self.assertEqual(argv[0], project.resolve().as_posix())
                    self.assertEqual(argv.count("--quick-generate"), int(is_quick))
                verify, = [row[2:] for row in commands if row[2] == "quick-verify"]
                parsed = project_manager.build_parser().parse_args(verify)
                self.assertEqual(parsed.mode, "quick" if is_quick else "auto")
                self.assertTrue(parsed.json)

            check_commands(guided, False)
            check_commands(quick, True)
            (quick / "README.md").touch()
            check_commands(quick, True)
            (quick / "design_spec.md").touch()
            check_commands(quick, False)
            (quick / "design_spec.md").rename(quick / "spec_lock.md")
            check_commands(quick, False)

    def test_quick_batch_and_error_help_use_current_conventions(self) -> None:
        from batch_validate import BatchValidator
        from error_helper import ErrorHelper

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo_ppt169_20261218"
            (project / "svg_output").mkdir(parents=True)
            (project / "svg_output/01_cover.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"/>', encoding="utf-8",
            )
            batch = BatchValidator()
            result = batch.validate_project(str(project))
            self.assertEqual(result["warnings"], [])
            self.assertTrue(result["is_valid"])
            self.assertEqual((batch.summary["missing_spec"], batch.summary["missing_readme"]), (0, 0))
            helper = str(ErrorHelper.ERROR_SOLUTIONS)
            self.assertIn("01_cover.svg", helper)
            self.assertNotIn("slide_01_cover.svg", helper)
            self.assertNotIn("§g", helper)

    def test_validate_native_ready_siblings_are_page_local(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "svg_output").mkdir()
            (project / "spec_lock.md").write_text(
                "## communication\n- audience: Team\n- objective: Decide\n- core_message: Growth\n",
                encoding="utf-8",
            )
            spec = project / "design_spec.md"
            heading = "#### Slide 01 - Trends\n- **Audience move**: Decide\n- **Relationships**: none\n"
            outline = (
                "<!-- ppt-master-schema: design-spec/v1 -->\n"
                "## I. Project Information\nTrends\n## II. Canvas Specification\n16:9\n"
                "## III. Visual Theme\nBriefing\n## IV. Typography System\nArial\n"
                "## V. Layout Principles\nOpen\n## VI. Icon Usage Specification\nNone\n"
                "## VIII. Image Resource List\n## IX. Content Outline\n" + heading
            )
            notes = "\n## X. Speaker Notes Requirements\n- **Generation**: disabled\n"
            chart = "- **Visualization**: chart/line_chart"
            valid = chart + "\n- **Native-ready**: `growth=yes`; margin=no"
            for body in (
                "", "- **Visualization**: none", "- **Visualization**: ",
                "- **Visualization**: process diagram", valid,
                "- **Visualization**: no-template-match\n- **Native-ready**: regional-heat=no",
                "- **Visualization (binding)**: table/record_table\n- **Native-ready**: data=yes",
            ):
                with self.subTest(body=body):
                    spec.write_text(outline + body + notes + chart, encoding="utf-8")
                    self.assertNotIn("Native-ready", self._run("validate", project))
            for body, reason in (
                (chart + "; Native-ready: growth=yes", "another bullet"),
                ("- **Content**: Sales; **Native-ready**: sales=yes", "another bullet"),
                ("- **Visualization**: table/record_table", "without a sibling"),
                (chart, "without a sibling"),
                (chart + "\n  - **Native-ready**: growth=yes", "without a sibling"),
                (chart + "\nNative-ready: growth=yes", "without a sibling"),
                (chart + "\n- **Native-ready**: growth=yes; margin=maybe", "malformed"),
                (chart + "\n- **Native-ready**: growth=yes margin=no", "malformed"),
                (chart + "\n- **Native-ready**: yes", "malformed"),
                (chart + "\n- **Native-ready**:", "malformed"),
                ("- **Native-ready**: =no", "malformed"),
            ):
                with self.subTest(body=body):
                    spec.write_text(
                        outline + valid + "\n" + heading.replace("01", "02") + body + notes,
                        encoding="utf-8",
                    )
                    output = self._run("validate", project, expected=1)
                    self.assertIn("Slide 02", output)
                    self.assertIn("Native-ready", output)
                    self.assertIn(reason, output)
                    self.assertNotIn("Slide 01", output)

    def test_missing_directory_and_invalid_stage_do_not_create_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing"
            self._run("next-commands", missing, expected=1)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                project_manager.main(["next-commands", str(missing), "--stage", "typo"])
            self.assertEqual(error.exception.code, 2)
            self.assertFalse(missing.exists())
