#!/usr/bin/env python3
"""
PPT Master - Prompt Audit Load Sets

Exercise manifest-defined load sets with synthetic token counts.

Usage:
    python3 -m unittest tests.test_prompt_audit

Examples:
    python3 -m unittest tests.test_prompt_audit.ThinLoadSetTests

Dependencies:
    Standard library and the local prompt auditor.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import prompt_audit  # noqa: E402


class ThinLoadSetTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.counts = {
            "entry.txt": 500,
            "route.txt": 750,
            "contract.txt": 1500,
            "quick.txt": 2750,
            "default.txt": 2750,
            "plan.txt": 2000,
            "confirm.txt": 2500,
        }
        self.sets = {
            "bootstrap.routing": {
                "files": ["entry.txt", "route.txt"],
                "max_tokens": 1250,
            },
            "generate.quick.core": {
                "include": ["bootstrap.routing"],
                "files": ["contract.txt", "quick.txt"],
                "max_tokens": 5500,
            },
            "generate.default.core": {
                "include": ["bootstrap.routing"],
                "files": ["contract.txt", "default.txt", "plan.txt"],
                "max_tokens": 7500,
            },
            "generate.default.confirm-ui": {
                "scope": "cumulative",
                "include": ["bootstrap.routing", "generate.default.core"],
                "files": ["confirm.txt"],
                "max_tokens": 10000,
            },
        }

    def _audit(self) -> dict:
        manifest = {
            "schema_version": 1,
            "audit_only": True,
            "runtime_consumed": False,
            "budget_policy": "fixed_upper_bound",
            "encoding": "o200k_base",
            "documents": {"include": ["*.txt"], "max_tokens": 20000},
            "load_sets": self.sets,
        }
        path = self.root / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        for filename, tokens in self.counts.items():
            (self.root / filename).write_text(str(tokens), encoding="utf-8")
        # Keep the full audit path independent of tiktoken and its network cache.
        with patch.object(prompt_audit, "_load_encoder") as encoder:
            encoder.return_value.encode.side_effect = lambda text, **kwargs: range(int(text))
            return prompt_audit.run_audit(self.root, path)

    def test_exact_ceilings_include_shared_bootstrap_once(self) -> None:
        report = self._audit()
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["coverage"]["covered"], len(self.counts))
        sets = {item["name"]: item for item in report["load_sets"]}
        self.assertEqual(sets.keys(), self.sets.keys())
        for name, config in self.sets.items():
            with self.subTest(name=name):
                self.assertEqual(sets[name]["status"], "pass")
                self.assertEqual(sets[name]["scope"], config.get("scope", "incremental"))
                self.assertEqual(sets[name]["tokens"]["max"], config["max_tokens"])
                self.assertEqual(sets[name]["max_tokens"], config["max_tokens"])
        self.assertEqual(len(sets["generate.quick.core"]["fixed_files"]), 4)
        self.assertEqual(len(sets["generate.default.core"]["fixed_files"]), 5)

    def test_one_token_overflow_affects_only_including_sets(self) -> None:
        for filename, affected in (
            ("entry.txt", set(self.sets)),
            ("quick.txt", {"generate.quick.core"}),
            ("plan.txt", {"generate.default.core", "generate.default.confirm-ui"}),
            ("confirm.txt", {"generate.default.confirm-ui"}),
        ):
            with self.subTest(filename=filename), patch.dict(self.counts, {filename: self.counts[filename] + 1}):
                report = self._audit()
                failed = {item["name"] for item in report["load_sets"] if item["status"] == "fail"}
                self.assertEqual(failed, affected)
                self.assertEqual(
                    [item["code"] for item in report["findings"]], ["BUDGET_LOAD_SET"] * len(affected),
                )

    def test_optional_selector_keeps_its_own_budget(self) -> None:
        self.counts.update({"extra-a.txt": 100, "extra-b.txt": 500})
        self.sets["support.custom"] = {
            "scope": "incremental",
            "files": [{"glob": "extra-*.txt", "select": 1}],
            "max_tokens": 500,
        }
        report = self._audit()
        self.assertEqual(report["findings"], [])
        extra = next(item for item in report["load_sets"] if item["name"] == "support.custom")
        self.assertEqual(extra["tokens"], {"min": 100, "typical": 300, "max": 500})

    def test_removed_runtime_read_still_requires_coverage(self) -> None:
        self.counts["unclassified.txt"] = 1
        self.assertEqual([item["code"] for item in self._audit()["findings"]], ["LOAD_COVERAGE_GAP"])
