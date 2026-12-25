from pathlib import Path

import py_bootstrap

import ts_linter_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A library sorts titles and lends books. Moving the comparison out of the
# call to sort keeps the same signature. The library chooses how to call lend.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The integration case covers the first run.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------


# A new copy lacks the local installation even if the machine has its own.
def test_a_missing_tool_names_the_install(test_grove: Path) -> None:
	(finding,) = ts_linter_py_module.lint()
	assert (finding.path, finding.code, finding.severity) == ("package.json", "tool-missing", "error")
	assert "pycli install_dependencies_py_script" in finding.message


# The local program exits before it can write anything.
def test_a_failed_run_names_the_configuration(test_grove: Path) -> None:
	tool = test_grove / "node_modules/.bin/eslint"
	tool.parent.mkdir(parents=True)
	tool.write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
	tool.chmod(0o755)
	(finding,) = ts_linter_py_module.lint()
	assert (finding.path, finding.code, finding.severity) == ("eslint.config.mjs", "tool-unread", "error")
	assert not finding.marked_by_extension


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------


# An editor rule can report a warning with a code of its own.
def test_a_warning_keeps_its_lines_and_rule() -> None:
	message = {"ruleId": "prefer-const", "severity": 1, "message": "Never reassigned", "line": 2, "endLine": 4}
	(warning,) = ts_linter_py_module._eslint_findings([{"filePath": "Shelf/Order.ts", "messages": [message]}])
	assert (warning.path, warning.start_line, warning.end_line) == ("Shelf/Order.ts", 2, 4)
	assert (warning.severity, warning.code) == ("warning", "prefer-const")


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------


# The same comparison works inline or by name. A helper with the same name
# in a different scope still needs named arguments.
def test_eslint_recognises_callbacks_by_binding_and_preserves_other_findings(test_grove: Path) -> None:
	shelf = _stage_shelf(test_grove)
	findings = ts_linter_py_module.lint()
	here = [finding for finding in findings if finding.path.startswith(shelf)]
	assert sorted((f.path, f.start_line, f.end_line, f.code, f.severity) for f in here) == [
		(shelf + "Broken.ts", 1, 1, "parse-error", "error"),
		(shelf + "Loan.ts", 2, 4, "named-arguments", "error"),
		(shelf + "Order.ts", 6, 6, "named-arguments", "error"),
		(shelf + "Unused.ts", 1, 1, "@typescript-eslint/no-unused-vars", "error"),
		(shelf + "Warning.ts", 1, 1, "lint", "warning"),
	]
	assert all(f.marked_by_extension for f in here)


def test_eslint_checks_the_committed_source_and_configuration(test_grove: Path) -> None:
	shelf = _stage_shelf(test_grove)
	(test_grove / shelf / "Unused.ts").write_text("export const amount = 1;\n")
	config = test_grove / "eslint.config.mjs"
	config.write_text(config.read_text().replace('"cogrove/named-arguments": "error"', '"cogrove/named-arguments": "off"'))

	def codes() -> set[str]:
		return {finding.code for finding in ts_linter_py_module.lint() if finding.path.startswith(shelf)}

	assert "named-arguments" in codes()
	version_control_py_module.commit_paths([config.name], message="Allow positional arguments")
	assert codes() == {"parse-error", "@typescript-eslint/no-unused-vars", "lint"}
	version_control_py_module.commit_paths([shelf + "Unused.ts"], message="Use the amount")
	assert codes() == {"parse-error", "lint"}


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------


_NODE_MODULES = py_bootstrap.GROVE_FOLDER_ROOT / "node_modules"


def _stage_shelf(root: Path) -> str:
	(root / "node_modules").symlink_to(_NODE_MODULES, target_is_directory=True)
	shelf = py_bootstrap.CULTIVAR_INSTANCES + "/Shelf/"
	folder = root / shelf
	folder.mkdir()
	files = {
		"Order.ts": (
			"function order(a: number, b: number) { return a - b; }\n"
			"export const titles = [2, 1].sort(order).sort((a, b) => a - b);\n"
			"const reverse = (a: number, b: number) => b - a;\n"
			"titles.sort(reverse);\n"
			"export function arrange() {\n"
			"    function order(a: number, b: number) { return a + b; }\n"
			"    return order(1, 2);\n"
			"}\n"
		),
		"Named.ts": "export function lend(book: string, { days = 3 } = {}) { return [book, days]; }\n",
		"Loan.ts": (
			"// The library sets this signature.\n"
			"export function lend(book: string, days: number) {\n"
			"    return [book, days];\n"
			"}\n"
		),
		"Broken.ts": "export const days: = 3;\n",
		"Unused.ts": "const days = 3;\n",
		"Warning.ts": "/* eslint-disable no-console */\nexport const days = 3;\n",
	}
	for name, text in files.items():
		(folder / name).write_text(text, encoding="utf-8")
	version_control_py_module.commit_paths([shelf], message="File the helpers")
	return shelf
