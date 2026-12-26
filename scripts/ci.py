"""Shared CI pins and conservative, deduplicated offline test selection."""

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from importlib.metadata import distribution, version
from pathlib import Path
from urllib.error import URLError
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CONFIG = ROOT / ".github/ci.json"
MIN_COVERAGE = 91
KNOWLEDGE_TESTS = "scripts/tests/test_assistant_knowledge.py"
MANIFEST = "custom_components/ninebot/manifest.json"


def query_replay_preview(paths: list[str], branch: str, base: str, head: str) -> bool:
    """Use the small read-only surface smoke only for a same-series patch preview."""
    if not re.fullmatch(r"preview/[0-9]+\.[0-9]+\.[0-9]+", branch) or MANIFEST not in paths:
        return False
    allowed = [
        "README*.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "docs/*.md",
        MANIFEST,
        "custom_components/ninebot/assistant_knowledge/catalog.json",
        *(
            "custom_components/ninebot/assistant_" + name + ".py"
            for name in ("api", "ask", "catalog", "queries")
        ),
        "custom_components/ninebot/frontend/archive-replay*.js",
        "custom_components/ninebot/frontend/fleet-browser.js",
        "custom_components/ninebot/frontend/history-network.js",
        "tests/browser/archive-replay.mjs",
        "tests/frontend/archive-replay-fixture.html",
        "tests/frontend/test_fleet_browser.mjs",
        "tests/frontend/test_history_network.mjs",
        "scripts/check_assistant_followups.py",
        "scripts/tests/test_assistant_knowledge.py",
        # The separate release-policy check exercises the workflow selector itself.
        "scripts/ci.py",
        "scripts/tests/test_ci.py",
        ".github/workflows/runtime.yaml",
        ".github/workflows/history-browser.yaml",
    ]
    if not all(matches(path, allowed) for path in paths):
        return False
    old, new = (
        json.loads(subprocess.check_output(["git", "show", f"{rev}:{MANIFEST}"], cwd=ROOT))
        for rev in (base, head)
    )
    before, after = old.pop("version"), new.pop("version")
    series, _, patch = before.rpartition(".")
    new_series, _, new_patch = after.rpartition(".")
    return (
        old == new
        and branch == f"preview/{after}"
        and series == new_series
        and patch.isdecimal()
        and int(new_patch) > int(patch)
    )


def matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def native_requirements(components: Path, domains: list[str]) -> list[str]:
    """Use the pinned installed Core's manifests, including declared dependencies."""
    pending, seen, requirements = list(domains), set(), set()
    while pending:
        domain = pending.pop()
        if domain in seen:
            continue
        seen.add(domain)
        manifest = json.loads((components / domain / "manifest.json").read_text())
        requirements.update(manifest.get("requirements", []))
        pending.extend(manifest.get("dependencies", []))
    return sorted(requirements)


def select(paths: list[str], config: dict, available: set[str]) -> dict:
    """Unknown runtime paths select all tests; known scopes form one union."""
    selected: set[str] = set()
    reasons: set[str] = set()
    boundaries = ["minimum"]
    standalone = False
    shared_frontend = False
    native_api = False
    for path in paths:
        if path in {
            "custom_components/ninebot/compat.py",
            "custom_components/ninebot/entity.py",
            "custom_components/ninebot/config_flow.py",
            "scripts/check_ha_api.py",
            ".github/ci.json",
        }:
            native_api = True
        if matches(
            path, ["custom_components/ninebot/assistant*.py", "scripts/check_assistant*.py"]
        ):
            native_api = True
        if matches(path, config["critical_paths"]):
            boundaries = ["minimum", "current"]
        if matches(path, ["examples/ride-replay/**", "tests/browser/ride-collections.mjs"]):
            standalone = True
            continue
        if matches(
            path, ["custom_components/ninebot/frontend/**", "tests/frontend/**", "tests/browser/**"]
        ):
            shared_frontend = True
            if matches(
                path,
                [
                    "custom_components/ninebot/frontend/ride-collection*.js",
                    "custom_components/ninebot/frontend/ride-quiz.js",
                    "custom_components/ninebot/frontend/trip-format.js",
                    "custom_components/ninebot/frontend/vendor/leaflet/leaflet-src.esm.js",
                ],
            ):
                standalone = True
            continue
        if path == "tests/fixtures/field_inventory/current-field-usage.json":
            # Curated descriptions are consumed only by the inventory contract tests.
            selected.add("tests/test_field_inventory.py")
            reasons.add("field-disposition")
            continue
        if path in {
            "tests/fixtures/assistant/evaluation-tasks.json",
            "tests/fixtures/assistant/evaluation-fixtures.json",
        }:
            # These inputs belong to the protocol tests and native API canary,
            # not to the HA runtime fixtures. Unknown fixture paths stay broad.
            native_api = True
            reasons.add("assistant-evaluation-input")
            continue
        if matches(path, config["shared_paths"]):
            selected.update(available)
            reasons.add("shared-test-input")
            continue
        if path in {"scripts/ci.py", ".github/ci.json"} or path.startswith(".github/workflows/"):
            selected.update(config["pipeline_tests"])
            reasons.add("pipeline-canary")
            continue
        grouped = False
        for name, group in config["groups"].items():
            if matches(path, group["paths"]) or path in group["tests"]:
                selected.update(group["tests"])
                reasons.add(name)
                grouped = True
        if path in available:
            selected.add(path)
            reasons.add("changed-test")
        if path.startswith("custom_components/ninebot/") and not grouped:
            selected.update(available)
            reasons.add("unmapped-runtime")
    tests = sorted(selected & available)
    return {
        "tests": tests,
        "native_api": native_api,
        "native_boundary": config["native_boundary"],
        "reasons": sorted(reasons),
        "frontend": standalone or shared_frontend,
        "standalone": standalone,
        "standalone_only": standalone
        and not shared_frontend
        and not {".github/workflows/history-browser.yaml", "scripts/ci.py"}.intersection(paths),
        "matrix": {
            "include": [{"boundary": name, **config["boundaries"][name]} for name in boundaries]
        },
    }


def changed_paths(base: str, head: str) -> list[str]:
    if not all(re.fullmatch(r"[0-9a-fA-F]{40}", sha) for sha in (base, head)):
        raise ValueError("Use full commit SHAs for the selected diff")
    result = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", f"{base}...{head}"], cwd=ROOT
    )
    return [path.decode() for path in result.split(b"\0") if path]


def install(config: dict, boundary: str, profile: bool = False) -> None:
    selected = config["boundaries"][boundary]
    expected = {"homeassistant": selected["ha"], "ninecli": config["tools"]["ninecli"]}
    if not profile:
        expected.update(
            {
                "pytest-homeassistant-custom-component": selected["plugin"],
                # Both pinned fixtures patch habluetooth.util.recover_adapter, removed in 10.
                "habluetooth": config["tools"]["habluetooth"],
                "mypy": config["tools"]["mypy"],
            }
        )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            *(f"{key}=={value}" for key, value in expected.items()),
        ],
        check=True,
    )
    subprocess.run([sys.executable, "-m", "pip", "check"], check=True)
    for name, expected_version in expected.items():
        if version(name) != expected_version:
            raise ValueError(f"Installed {name} does not match the selected CI boundary")


def pytest_command(tests: list[str], available: set[str]) -> list[str]:
    """Complete selected suites produce candidate coverage in the same run."""
    if not tests or not isinstance(tests, list) or not set(tests) <= available:
        raise ValueError("The CI plan must name existing offline test files")
    coverage = (
        [
            "--cov",
            "--cov-branch",
            f"--cov-fail-under={MIN_COVERAGE}",
            "--cov-report=term-missing",
            "--cov-report=xml",
            KNOWLEDGE_TESTS,
        ]
        if set(tests) == available
        else []
    )
    return [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "--maxfail=3",
        "--junitxml=test-results.xml",
        "-o",
        "faulthandler_timeout=60",
        *coverage,
        *tests,
    ]


def check_coverage(path: Path) -> None:
    """A rounded display must never promote a run whose exact counts are below the gate."""
    report = ElementTree.parse(path).getroot()
    covered = int(report.attrib["lines-covered"]) + int(report.attrib["branches-covered"])
    total = int(report.attrib["lines-valid"]) + int(report.attrib["branches-valid"])
    if total <= 0 or not 0 <= covered <= total or 100 * covered < MIN_COVERAGE * total:
        raise ValueError(
            f"Coverage gate requires {MIN_COVERAGE}% of statements and branches, "
            f"observed {covered}/{total}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--plan", action="store_true")
    action.add_argument("--matrix", action="store_true")
    action.add_argument("--install", choices=("minimum", "current"))
    action.add_argument("--install-native", action="store_true")
    action.add_argument("--run-tests", type=Path)
    action.add_argument("--run-full", action="store_true")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    config = json.loads(CONFIG.read_text())
    available = {str(path.relative_to(ROOT)) for path in (ROOT / "tests").rglob("test_*.py")}
    if args.install_native:
        native = config["native_boundary"]
        expected = f"homeassistant=={native['ha']}"
        subprocess.run([sys.executable, "-m", "pip", "install", expected], check=True)
        if version("homeassistant") != native["ha"]:
            raise ValueError("Installed native API boundary differs from the configured version")
        components = Path(
            str(distribution("homeassistant").locate_file("homeassistant/components"))
        )
        requirements = native_requirements(components, native["integrations"])
        subprocess.run([sys.executable, "-m", "pip", "install", *requirements], check=True)
        subprocess.run([sys.executable, "-m", "pip", "check"], check=True)
        return
    if args.install:
        install(config, args.install, args.profile)
        return
    if args.run_full or args.run_tests:
        tests = (
            sorted(available) if args.run_full else json.loads(args.run_tests.read_text())["tests"]
        )
        subprocess.run(pytest_command(tests, available), cwd=ROOT, check=True)
        if set(tests) == available:
            check_coverage(ROOT / "coverage.xml")
        return
    if args.matrix:
        result = {
            "include": [{"boundary": name, **value} for name, value in config["boundaries"].items()]
        }
        if output := os.environ.get("GITHUB_OUTPUT"):
            with open(output, "a") as stream:
                stream.write(f"matrix={json.dumps(result)}\n")
    else:
        if not args.base or not args.head:
            parser.error("--plan requires --base and --head")
        paths = changed_paths(args.base, args.head)
        result = select(paths, config, available)
        if query_replay_preview(
            paths, os.environ.get("CI_PREVIEW_BRANCH", ""), args.base, args.head
        ):
            result["tests"] = ["tests/test_assistant_ask.py"] if result["native_api"] else []
            result["matrix"]["include"] = [
                {"boundary": "minimum", **config["boundaries"]["minimum"]}
            ]
            result["reasons"].append("query-replay-preview")
            result["query_replay_preview"] = True
        if os.environ.get("CI_REUSE_FULL_VALIDATION") == "true":
            from scripts.ci_evidence import find_full_run
            from scripts.publish_release import GitHub

            try:
                evidence = find_full_run(
                    GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"]), ROOT, args.head
                )
            except (RuntimeError, ValueError, KeyError, URLError):
                evidence = None
            if evidence:
                result["reused_full_validation"] = evidence
                result["tests"] = []
                result["reasons"].append("verified-full-validation-reuse")
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a") as stream:
                stream.write(f"runtime={str(bool(result['tests'])).lower()}\n")
                stream.write(f"frontend={str(result['frontend']).lower()}\n")
                stream.write(f"standalone={str(result['standalone']).lower()}\n")
                stream.write(f"standalone_only={str(result['standalone_only']).lower()}\n")
                preview = str(result.get("query_replay_preview", False)).lower()
                stream.write(f"query_replay_preview={preview}\n")
                stream.write(f"matrix={json.dumps(result['matrix'])}\n")
                stream.write(f"plan={json.dumps(result)}\n")
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
