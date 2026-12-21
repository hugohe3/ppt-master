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
    Standard library and project_management.paths.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from .paths import SCRIPTS_DIR


_SCAFFOLD = "manual only, needs format in folder name and absent file"
_QUICK = "Quick Mode adds --quick-generate"
_PREFLIGHT = ("batch", "--input", "-", "--check-only")
_FRAGMENTS = "array, replace --check-only with --output-dir DIR for fragments"
_QUERIES = ("--batch", "{project}/images/image_queries.json", "-o", "{project}/images")
_COMMANDS = {
    "strategy": (
        (("project_manager.py", "scaffold-spec", "{project}"), _SCAFFOLD),
        (("project_manager.py", "scaffold-lock", "{project}"), _SCAFFOLD),
        (("project_manager.py", "validate", "{project}"), "after compile-lock in Guided Mode"),
    ),
    "assets": (
        (("image_search.py", *_QUERIES, "--save-candidates"), "omit --save-candidates without vision"),
        (("image_search.py", "--promote-batch", "-", *_QUERIES), "reviewed candidate, filename, purpose, slide"),
    ),
    "author": (
        (("data_visual_svg.py", *_PREFLIGHT), f"describe TYPE, render for one, {_FRAGMENTS}"),
        (("diagram_fragment_svg.py", *_PREFLIGHT), f"describe KIND, render for one, {_FRAGMENTS}"),
        (("svg_components.py", "expand", "{project}"), "project-local fragments only, describe for syntax"),
        (("svg_quality_checker.py", "{project}", "--canonical-authoring", "--stage", "final", "--receipt", "json"),
         f"use --stage early after P05 for 7+ pages, {_QUICK}"),
        (("data_visual_svg.py", "verify", "{project}", "--json"), "native charts, before final checker in Quick Mode"),
    ),
    "finalize": (
        (("animation_config.py", "scaffold", "{project}", "--auto-plan"), "new motion, list-groups for hints"),
        (("animation_config.py", "validate", "{project}"), "with animations.json"),
        (("finalize_svg.py", "{project}"), "Guided Mode only"),
        (("svg_to_pptx.py", "{project}"), _QUICK),
        (("pptx_delivery_check.py", "<printed_output.pptx>", "--json"),
         "after export, --pdf <rendered.pdf> only for a matching existing render, never install or run LibreOffice"),
    ),
}
COMMAND_STAGES = ("all", *_COMMANDS)


def _command(script: str, *args: str) -> str:
    return shlex.join(["python3", (SCRIPTS_DIR / script).as_posix(), *args])


def next_commands_hint(project: str, stage: str = "all") -> str:
    """Point human-readable receipts at one project-bound command list."""
    path = Path(project).resolve().as_posix()
    return "Next commands: " + _command("project_manager.py", "next-commands", path, "--stage", stage)


def next_commands(project: Path, stage: str = "all") -> str:
    """Show selected examples in workflow order, quoting each argument independently."""
    path = project.resolve().as_posix()
    if path.splitlines() != [path]:
        raise ValueError("next-commands requires a single-line project path")
    stages = _COMMANDS if stage == "all" else (stage,)
    lines = []
    for key in stages:
        for (script, *args), note in _COMMANDS[key]:
            command = _command(script, *(arg.format(project=path) for arg in args))
            lines.append(f"{command}  # {note}")
    return "\n".join(lines)
