"""Offline CI selection contracts; no dependency installation or cloud calls."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.ci import (
    CONFIG,
    KNOWLEDGE_TESTS,
    MANIFEST,
    ROOT,
    changed_paths,
    check_coverage,
    install,
    native_requirements,
    pytest_command,
    query_replay_preview,
    select,
)


class ScopeTests(unittest.TestCase):
    def test_read_only_preview_uses_the_small_gate(self):
        files = [MANIFEST, "custom_components/ninebot/assistant_queries.py"]
        branch = "preview/2.2.16"
        for previous, requirements, expected in (
            ("2.2.15", [], True),
            ("2.2.17", [], False),
            ("2.1.15", [], False),
            ("2.2.15", ["new_dependency"], False),
        ):
            manifests = [
                dict(version=previous, requirements=[]),
                dict(version="2.2.16", requirements=requirements),
            ]
            with (
                self.subTest(previous=previous, requirements=requirements),
                patch("scripts.ci.subprocess.check_output", side_effect=map(json.dumps, manifests)),
            ):
                self.assertEqual(query_replay_preview(files, branch, "base", "head"), expected)
        self.assertFalse(query_replay_preview(files, "main", "base", "head"))
        self.assertFalse(
            query_replay_preview(
                [*files, "custom_components/ninebot/storage.py"], branch, "base", "head"
            )
        )

    def test_native_manifest_dependencies_are_deduplicated_and_cycles_terminate(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for domain, manifest in {
                "mcp_server": {"dependencies": ["conversation"], "requirements": ["mcp==2.3.0"]},
                "conversation": {
                    "dependencies": ["mcp_server"],
                    "requirements": ["hassil==3.12.1"],
                },
            }.items():
                (root / domain).mkdir()
                (root / domain / "manifest.json").write_text(json.dumps(manifest))
            self.assertEqual(
                native_requirements(root, ["mcp_server", "conversation"]),
                ["hassil==3.12.1", "mcp==2.3.0"],
            )

    def setUp(self):
        self.config = json.loads(CONFIG.read_text())
        self.available = {
            str(path.relative_to(ROOT)) for path in (ROOT / "tests").rglob("test_*.py")
        }

    def plan(self, *paths):
        return select(list(paths), self.config, self.available)

    def test_same_repository_reuse_keeps_forks_on_the_scoped_plan(self):
        workflow = (ROOT / ".github/workflows/runtime.yaml").read_text()
        self.assertIn(
            "CI_REUSE_FULL_VALIDATION: ${{ "
            "github.event.pull_request.head.repo.full_name == github.repository }}",
            workflow,
        )
        self.assertIn("verified-full-validation-reuse", (ROOT / "scripts/ci.py").read_text())
        self.assertIn(
            "tests/test_async_utils.py",
            self.plan("custom_components/ninebot/async_utils.py")["tests"],
        )

    def test_charge_inputs_keep_their_runtime_consumers(self):
        plan = self.plan("custom_components/ninebot/battery.py")
        self.assertNotIn("unmapped-runtime", plan["reasons"])
        self.assertTrue(
            {
                "tests/test_battery.py",
                "tests/test_setup_entities.py",
                "tests/test_debug_and_model_options.py",
                "tests/test_assistant_queries.py",
                "tests/test_services.py",
                "tests/test_vehicle_events.py",
            }
            <= set(plan["tests"])
        )
        blueprint = self.plan("blueprints/automation/ninebot/departure_charge.yaml")
        self.assertIn("tests/test_vehicle_events.py", blueprint["tests"])
        self.assertIn("services", self.plan("custom_components/ninebot/services.yaml")["reasons"])
        self.assertIn(
            "unmapped-runtime", self.plan("custom_components/ninebot/new_backend.py")["reasons"]
        )

    def test_documentation_does_not_request_a_runtime_environment(self):
        plan = self.plan("README.md", "docs/guide.md")
        self.assertEqual(plan["tests"], [])
        self.assertFalse(plan["frontend"])

    def test_publication_documentation_gate_has_no_path_filter(self):
        workflow = (ROOT / ".github/workflows/documentation.yaml").read_text()
        self.assertNotIn("paths:", workflow.split("permissions:", 1)[0])
        self.assertIn("branches: [main, dev]", workflow)

    def test_each_runtime_python_file_selects_offline_tests(self):
        for path in (ROOT / "custom_components/ninebot").glob("*.py"):
            with self.subTest(path=path.name):
                self.assertTrue(self.plan(str(path.relative_to(ROOT)))["tests"])

    def test_native_api_only_for_relevant_contract_changes(self):
        self.assertFalse(self.plan("docs/guide.md")["native_api"])
        self.assertFalse(self.plan("custom_components/ninebot/adapters.py")["native_api"])
        self.assertTrue(self.plan("custom_components/ninebot/compat.py")["native_api"])
        self.assertTrue(self.plan("custom_components/ninebot/config_flow.py")["native_api"])
        self.assertEqual(
            self.plan("scripts/check_ha_api.py")["native_boundary"], self.config["native_boundary"]
        )

    def test_assistant_scope_includes_native_boundary_and_related_lifecycle(self):
        plan = self.plan("custom_components/ninebot/assistant_api.py")
        self.assertTrue(plan["native_api"])
        self.assertIn("tests/test_assistant_lifecycle.py", plan["tests"])
        self.assertNotIn("unmapped-runtime", plan["reasons"])
        self.assertEqual(len(plan["matrix"]["include"]), 2)
        canary = self.plan("scripts/check_assistant_mcp.py")
        self.assertTrue(canary["native_api"])
        self.assertIn("tests/test_assistant_limits.py", canary["tests"])
        corpus = self.plan("custom_components/ninebot/assistant_knowledge/catalog.json")
        self.assertIn("assistant", corpus["reasons"])
        self.assertNotIn("unmapped-runtime", corpus["reasons"])

    def test_vehicle_cache_keeps_related_native_and_client_checks_without_full_fallback(self):
        for path in (
            "custom_components/ninebot/vehicle_cache.py",
            "custom_components/ninebot/native_control.py",
            "tests/test_native_control.py",
            "tests/test_vehicle_cache.py",
            "tests/test_native_cache_routing.py",
        ):
            with self.subTest(path=path):
                plan = self.plan(path)
                self.assertNotIn("unmapped-runtime", plan["reasons"])
                self.assertIn("history", plan["reasons"])
                self.assertLess(len(plan["tests"]), len(self.available))
                for test in (
                    "tests/test_vehicle_cache.py",
                    "tests/test_native_cache_routing.py",
                    "tests/test_client.py",
                    "tests/test_coordinator.py",
                    "tests/test_query_broker.py",
                ):
                    self.assertIn(test, plan["tests"])

    def test_new_unmapped_runtime_is_conservative(self):
        plan = self.plan("custom_components/ninebot/future_protocol.py")
        self.assertEqual(set(plan["tests"]), self.available)
        self.assertIn("unmapped-runtime", plan["reasons"])

    def test_live_paths_and_new_polling_modules_select_the_live_contract(self):
        for name in ("realtime", "query_broker", "const", "control_results", "polling_policy"):
            with self.subTest(name=name):
                plan = self.plan(f"custom_components/ninebot/{name}.py")
                self.assertIn("tests/test_coordinator.py", plan["tests"])
                self.assertIn("tests/test_control_polling.py", plan["tests"])

    def test_overlapping_scopes_are_unioned_once(self):
        plan = self.plan(
            "custom_components/ninebot/coordinator.py", "custom_components/ninebot/daily_sync.py"
        )
        self.assertEqual(len(plan["tests"]), len(set(plan["tests"])))
        self.assertIn("tests/test_statistics_continuity.py", plan["tests"])

    def test_critical_configuration_keeps_both_boundaries(self):
        plan = self.plan("custom_components/ninebot/config_flow.py")
        self.assertEqual(
            [row["boundary"] for row in plan["matrix"]["include"]], ["minimum", "current"]
        )

    def test_frontend_and_shared_test_inputs(self):
        self.assertTrue(self.plan("custom_components/ninebot/frontend/route-map.js")["frontend"])
        self.assertEqual(self.plan("custom_components/ninebot/frontend/route-map.js")["tests"], [])
        standalone = self.plan("examples/ride-replay/gpx.mjs", "docs/history.md")
        self.assertTrue(standalone["frontend"] and standalone["standalone_only"])
        self.assertEqual(standalone["tests"], [])
        for dependency in ("trip-format.js", "vendor/leaflet/leaflet-src.esm.js"):
            with self.subTest(dependency=dependency):
                plan = self.plan(f"custom_components/ninebot/frontend/{dependency}")
                self.assertTrue(plan["standalone"] and plan["frontend"])
                self.assertFalse(plan["standalone_only"])
        self.assertFalse(
            self.plan("custom_components/ninebot/frontend/assistant-review.js")["standalone"]
        )
        for shared in ("custom_components/ninebot/frontend/route-map.js", "scripts/ci.py"):
            with self.subTest(shared=shared):
                mixed = self.plan("tests/browser/ride-collections.mjs", shared)
                self.assertTrue(mixed["standalone"])
                self.assertFalse(mixed["standalone_only"])
        for path in ("tests/conftest.py", "tests/fixtures/example.json", "pyproject.toml"):
            self.assertEqual(set(self.plan(path)["tests"]), self.available)

    def test_descriptive_inventory_is_checked_without_broadening_recorded_fixture_scope(self):
        inventory = "tests/fixtures/field_inventory/current-field-usage.json"
        self.assertEqual(self.plan(inventory)["tests"], ["tests/test_field_inventory.py"])
        self.assertIn("field-disposition", self.plan(inventory)["reasons"])
        for path in (
            "tests/fixtures/ninecli/0.1.7/status-01.json",
            "tests/fixtures/field_inventory/source-map.json",
            "tests/fixtures/field_inventory/future.json",
        ):
            with self.subTest(path=path):
                plan = self.plan(inventory, path)
                self.assertEqual(set(plan["tests"]), self.available)
                self.assertIn("shared-test-input", plan["reasons"])

    def test_assistant_evaluation_inputs_keep_native_checks_and_unknown_fixtures_broad(self):
        for path in (
            "tests/fixtures/assistant/evaluation-tasks.json",
            "tests/fixtures/assistant/evaluation-fixtures.json",
        ):
            with self.subTest(path=path):
                plan = self.plan(path)
                self.assertTrue(plan["native_api"])
                self.assertEqual(plan["tests"], [])
                self.assertIn("assistant-evaluation-input", plan["reasons"])
                mixed = self.plan(path, "tests/fixtures/assistant/future.json")
                self.assertEqual(set(mixed["tests"]), self.available)
                self.assertTrue(mixed["native_api"])

    def test_changed_test_and_ci_self_changes(self):
        plan = select(
            ["tests/test_future.py"], self.config, self.available | {"tests/test_future.py"}
        )
        self.assertIn("tests/test_future.py", plan["tests"])
        for path in ("scripts/ci.py", ".github/ci.json", ".github/workflows/runtime.yaml"):
            self.assertEqual(set(self.plan(path)["tests"]), set(self.config["pipeline_tests"]))

    def test_group_files_exist_and_dependency_pin_matches_runtime(self):
        for group in self.config["groups"].values():
            self.assertLessEqual(set(group["tests"]), self.available)
        self.assertLessEqual(set(self.config["pipeline_tests"]), self.available)
        manifest = json.loads((ROOT / "custom_components/ninebot/manifest.json").read_text())
        self.assertIn(f"ninecli=={self.config['tools']['ninecli']}", manifest["requirements"])
        for row in self.config["boundaries"].values():
            self.assertEqual(set(row), {"python", "ha", "plugin", "habluetooth"})

    def test_complete_selected_suite_collects_coverage_without_a_second_run(self):
        command = pytest_command(sorted(self.available), self.available)
        self.assertIn("--cov-fail-under=91", command)
        self.assertIn("--cov-report=xml", command)
        self.assertEqual(command.count(KNOWLEDGE_TESTS), 1)
        self.assertEqual(command.count("-m"), 1)
        partial = pytest_command(["tests/test_coordinator.py"], self.available)
        self.assertFalse(any(arg.startswith("--cov") for arg in partial))
        self.assertNotIn(KNOWLEDGE_TESTS, partial)

    def test_coverage_uses_exact_statement_and_branch_counts(self):
        with TemporaryDirectory() as directory:
            report = Path(directory) / "coverage.xml"
            for branches, passes in ((6399, False), (6400, True), (6401, True)):
                with self.subTest(branches=branches):
                    report.write_text(
                        '<coverage lines-covered="30000" lines-valid="32000" '
                        f'branches-covered="{branches}" branches-valid="8000"/>'
                    )
                    if passes:
                        check_coverage(report)
                    else:
                        with self.assertRaisesRegex(ValueError, "36399/40000"):
                            check_coverage(report)

    def test_test_runner_rejects_empty_or_unavailable_inputs(self):
        for tests in ([], ["tests/not-present.py"]):
            with self.assertRaises(ValueError):
                pytest_command(tests, self.available)

    @patch("scripts.ci.subprocess.check_output")
    def test_renames_and_deletions_keep_both_paths(self, output):
        output.return_value = (
            b"custom_components/ninebot/old.py\0custom_components/ninebot/new.py\0"
        )
        self.assertEqual(len(changed_paths("a" * 40, "b" * 40)), 2)
        self.assertIn("--no-renames", output.call_args.args[0])
        self.assertIn("a" * 40 + "..." + "b" * 40, output.call_args.args[0])
        with self.assertRaises(ValueError):
            changed_paths("dev; ignored", "b" * 40)

    def test_diverged_topic_does_not_select_unrelated_base_changes(self):
        import subprocess
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", "-C", directory, *args], text=True).strip()

            git("init", "--quiet", "-b", "main")
            git("config", "user.name", "Synthetic")
            git("config", "user.email", "synthetic@example.invalid")
            (repo / "README.md").write_text("baseline")
            git("add", ".")
            git("commit", "--quiet", "-m", "baseline")
            git("switch", "--quiet", "-c", "topic")
            (repo / "README.md").write_text("topic documentation")
            git("commit", "--quiet", "-am", "docs")
            head = git("rev-parse", "HEAD")
            git("switch", "--quiet", "main")
            (repo / "custom_components").mkdir()
            (repo / "custom_components/unrelated.py").write_text("# other topic")
            git("add", ".")
            git("commit", "--quiet", "-m", "unrelated runtime")
            base = git("rev-parse", "HEAD")
            with patch("scripts.ci.ROOT", repo):
                paths = changed_paths(base, head)
            self.assertEqual(paths, ["README.md"])
            self.assertEqual(self.plan(*paths)["tests"], [])

    @patch("scripts.ci.version")
    @patch("scripts.ci.subprocess.run")
    def test_install_checks_the_exact_boundary_and_dependency_consistency(self, run, installed):
        for boundary, selected in self.config["boundaries"].items():
            installed.side_effect = {
                "homeassistant": selected["ha"],
                "pytest-homeassistant-custom-component": selected["plugin"],
                "habluetooth": selected["habluetooth"],
                **self.config["tools"],
            }.__getitem__
            run.reset_mock()
            install(self.config, boundary)
            packages = run.call_args_list[0].args[0]
            self.assertIn(f"homeassistant=={selected['ha']}", packages)
            self.assertIn(f"habluetooth=={selected['habluetooth']}", packages)
            self.assertEqual(run.call_args_list[1].args[0][-2:], ["pip", "check"])
        installed.return_value = "incorrect"
        installed.side_effect = None
        with self.assertRaises(ValueError):
            install(self.config, "current")


if __name__ == "__main__":
    unittest.main()
