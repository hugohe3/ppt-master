#!/usr/bin/env python3
"""
PPT Master - Project Command Reference

Render command examples without running tools or reading project contents.
See docs/svg-pipeline.md for usage.

Usage:
    python3 scripts/project_manager.py next-commands <project_path> [--stage STAGE]

Examples:
    python3 scripts/project_manager.py next-commands projects/demo --stage author

Dependencies:
    Standard library, project_utils and project_management.paths.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

from project_utils import _DESIGN_SPEC_NAMES

from .paths import SCRIPTS_DIR


_PREFLIGHT = ("batch", "--input", "-", "--check-only")
_FRAGMENTS = "array, replace --check-only with --output-dir DIR for fragments"
_QUERIES = ("--batch", "{project}/images/image_queries.json", "-o", "{project}/images")
_EARLY_CHECK = "use --stage early after P05 for 7+ pages"
_PUBLISH = "review the preview then run the printed --publish-draft command"
_COMMANDS = {
    "strategy": (
        (("project_manager.py", "compile-lock", "{project}"), "after any review of design_spec.md"),
        (("project_manager.py", "validate", "{project}"), "after compile-lock in Guided Mode"),
    ),
    "assets": (
        (("image_search.py", *_QUERIES, "--save-candidates"), "omit --save-candidates without vision"),
        (("image_search.py", "--promote-batch", "-", *_QUERIES), "reviewed candidate, filename, purpose, slide"),
    ),
    "author": (
        (("svg_editor/server.py", "{project}", "--live", "--daemon"),
         "local interactive Live Preview before P01 (R34)"),
        (("data_visual_svg.py", *_PREFLIGHT), f"describe TYPE, render for one, {_FRAGMENTS}"),
        (("diagram_fragment_svg.py", *_PREFLIGHT), f"describe KIND, render for one, {_FRAGMENTS}"),
        (("svg_components.py", "expand", "{project}"), "project-local fragments only, describe for syntax"),
        (("svg_quality_checker.py", "{project}", "--canonical-authoring", "--stage", "final", "--receipt", "json"),
         f"{_EARLY_CHECK}, Quick Mode adds --quick-generate, quick-verify runs final"),
        (("data_visual_svg.py", "verify", "{project}", "--json"), "native charts, before quick-verify"),
    ),
    "finalize": (
        (("animation_config.py", "scaffold", "{project}", "--auto-plan"),
         "new motion, list-groups for hints, quick-verify validates animations.json"),
        (("project_manager.py", "quick-verify", "{project}", "--json"),
         f"preferred for Quick and Guided Mode, {_PUBLISH}"),
        (("finalize_svg.py", "{project}"), "manual Guided Mode preview only, included in quick-verify"),
        (("svg_to_pptx.py", "{project}"), "manual Guided Mode export only"),
        (("pptx_delivery_check.py", "<printed_output.pptx>", "--json"),
         "after manual export, --pdf <rendered.pdf> only for a matching existing render"),
    ),
}
COMMAND_STAGES = ("all", *_COMMANDS, "verify")


def active_python_command() -> str:
    """Return the active Python executable path without dereferencing venv symlinks."""
    return sys.executable or "python3"


def format_cli_command(argv: list[str] | tuple[str, ...], *, platform: str | None = None) -> str:
    """Quote a runnable CLI command for the host shell (POSIX shlex, Windows list2cmdline)."""
    target_platform = platform if platform is not None else sys.platform
    if target_platform.startswith("win") or target_platform == "nt":
        return subprocess.list2cmdline(list(argv))
    return shlex.join(argv)


def script_command(script: str, *args: str) -> str:
    """Quote a runnable command for a bundled script using the active interpreter."""
    return format_cli_command([active_python_command(), (SCRIPTS_DIR / script).as_posix(), *args])


def next_commands_hint(project: str, stage: str = "all") -> str:
    """Point human-readable receipts at one project-bound command list."""
    path = Path(project).resolve().as_posix()
    return "Next commands: " + script_command("project_manager.py", "next-commands", path, "--stage", stage)


def next_commands(project: Path, stage: str = "all") -> str:
    """Show selected examples in workflow order, quoting each argument independently."""
    path = project.resolve().as_posix()
    if path.splitlines() != [path]:
        raise ValueError("next-commands requires a single-line project path")
    if stage == "verify":
        stage = "finalize"
    # Guided init creates both paths before the design and lock exist.
    guided_init = (project / "README.md").is_file() and (project / "live_preview").is_dir()
    quick = (project / "svg_output").is_dir() and not guided_init and not any(
        (project / name).is_file() for name in ("spec_lock.md", *_DESIGN_SPEC_NAMES)
    )
    stages = _COMMANDS if stage == "all" else (stage,)
    lines = []
    for key in stages:
        for (script, *args), note in _COMMANDS[key]:
            if quick:
                if script == "finalize_svg.py":
                    continue
                if script in {"svg_quality_checker.py", "svg_to_pptx.py"}:
                    args.insert(1, "--quick-generate")
                    note = _EARLY_CHECK if script == "svg_quality_checker.py" else "manual Quick Mode export only"
                elif script == "project_manager.py" and args[0] == "quick-verify":
                    args.extend(("--mode", "quick"))
                    note = _PUBLISH
            command = script_command(script, *(arg.format(project=path) for arg in args))
            lines.append(f"{command}  # {note}")
    return "\n".join(lines)
