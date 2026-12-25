import sys
from pathlib import Path

import pytest

import py_bootstrap

import linter_py_module
from quality_gate_py_module import checked_files


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A language extension marks a typo while the writer edits the file. On commit,
# the `@Quality Gate` needs the same verdict even if the tool can no longer run.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------


# A clean file gives an empty report.
def test_an_empty_list_means_no_findings() -> None:
	assert _run("[]") == []


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------


# But a missing report can also look empty.
@pytest.mark.parametrize("output", ["", "broken", "{}", "[null]", "[{}]"])
def test_an_unreadable_report_fails_even_on_exit_zero(output: str) -> None:
	(finding,) = _run(output)
	assert (finding.code, finding.severity, finding.path) == ("tool-unread", "error", "lint.toml")
	assert not finding.marked_by_extension


# And the process can abort after reporting a warning.
def test_a_warning_cannot_hide_a_failed_run() -> None:
	warning, error = _run('[{"file": "Shelf/Story.txt"}]', status=2)
	assert (warning.severity, warning.path, warning.marked_by_extension) == ("warning", "Shelf/Story.txt", True)
	assert (error.code, error.severity, error.marked_by_extension) == ("tool-unread", "error", False)


# A tool can disappear between discovery and the call.
def test_a_tool_that_cannot_start_names_the_install(tmp_path: Path) -> None:
	with checked_files() as files:
		(finding,) = linter_py_module.run_linter(
			[str(tmp_path / "missing")], files=files, tool="spelling", dependency="packages.txt", config="lint.toml", translate=_warnings
		)
	assert (finding.path, finding.code) == ("packages.txt", "tool-missing")
	assert "pycli install_dependencies_py_script" in finding.message


# A diagnostic with only a first line marks that line alone.
def test_an_absolute_path_and_single_line_reach_the_editor() -> None:
	(finding,) = _warnings([{"file": str(py_bootstrap.GROVE_FOLDER_ROOT / "Shelf/Story.txt")}])
	assert (finding.path, finding.start_line, finding.end_line) == ("Shelf/Story.txt", 4, 4)


# But a broken diagnostic must not place a mark on the wrong file or line.
@pytest.mark.parametrize(
	"change",
	[
		{"filename": "../elsewhere"},
		{"filename": ""},
		{"code": ""},
		{"message": None},
		{"severity": "unknown"},
		{"start_line": 0},
		{"start_line": "4"},
		{"end_line": 2},
	],
)
def test_an_invalid_diagnostic_is_refused(change: dict) -> None:
	values = dict(filename="Story.txt", code="spelling", message="Typo", severity="warning", start_line=4, end_line=4)
	with pytest.raises((TypeError, ValueError)):
		linter_py_module.source_finding(**(values | change))


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# Both operations are public.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# Each language exercises its own installed tool.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------


def _warnings(report: list[dict]) -> list:
	return [
		linter_py_module.source_finding(
			entry["file"], code="spelling", severity="warning", message="Typo", start_line=4, end_line=None
		)
		for entry in report
	]


def _run(output: str, *, status: int = 0) -> list:
	with checked_files() as files:
		return linter_py_module.run_linter(
			[sys.executable, "-c", f"print({output!r}); raise SystemExit({status})"],
			files=files, tool="spelling",
			dependency="packages.txt",
			config="lint.toml",
			translate=_warnings,
		)
