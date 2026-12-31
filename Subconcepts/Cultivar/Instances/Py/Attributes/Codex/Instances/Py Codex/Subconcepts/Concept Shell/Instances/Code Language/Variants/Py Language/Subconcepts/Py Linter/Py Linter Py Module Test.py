import ast
from pathlib import Path

import pytest

import py_bootstrap

import py_linter_py_module
import version_control_py_module
from quality_gate_py_module import Finding


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A library orders books with a comparison callback. The same Python file
# defines a lending period. Only the caller of the comparison sets its signature.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The integration case covers the first run.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------


# The library is opened on a machine with an incomplete installation.
def test_a_missing_tool_names_the_install(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(py_linter_py_module.importlib.util, "find_spec", lambda name: None)
	(finding,) = py_linter_py_module.lint()
	assert (finding.path, finding.code, finding.severity) == ("requirements.lock", "tool-missing", "error")
	assert "pycli install_dependencies_py_script" in finding.message


# The tool is installed, but its settings are broken.
def test_a_failed_run_names_the_configuration(test_grove: Path) -> None:
	(test_grove / "pyproject.toml").write_text("[tool.ruff.lint]\nselect = [invalid]\n", encoding="utf-8")
	version_control_py_module.commit_paths(["pyproject.toml"], message="Break the configuration")
	(finding,) = py_linter_py_module.lint()
	assert (finding.path, finding.code, finding.severity) == ("pyproject.toml", "tool-unread", "error")
	assert not finding.marked_by_extension


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------


# Ordinary methods and helpers follow the rule even in a file with callbacks and overrides.
def test_positional_overflow_allows_only_the_subject_positional() -> None:
	tree = ast.parse(
		"import importlib.abc\n"
		"def ok(subject, *, other): pass\n"
		"def wide(subject, other): pass\n"
		"def variadic(*args, root): pass\n"
		"def mixed(root, *args): pass\n"
		"def fake(name, path): pass\n"
		"patch(shutil, 'which', fake)\n"
		"def replacement(self, *args): pass\n"
		"Popen.__init__ = replacement\n"
		"class Thing:\n"
		"    def method(self, subject, *, other): pass\n"
		"    def wide_method(self, subject, other): pass\n"
		"    def __eq__(self, other): pass\n"
		"    @staticmethod\n"
		"    def pair(left, right): pass\n"
		"class Finder(importlib.abc.MetaPathFinder):\n"
		"    def find_spec(self, fullname, path, target=None): pass\n"
		"class Local(Thing):\n"
		"    def extra(self, first, second): pass\n"
	)
	assert py_linter_py_module._positional_overflow(tree, is_test=False) == [
		(3, "`wide` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(5, "`mixed` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(12, "`wide_method` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(15, "`pair` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(19, "`extra` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
	]


# A callback used by a nested function leaves unrelated declarations alone.
def test_a_callback_excuses_only_the_declaration_its_caller_uses() -> None:
	tree = ast.parse(
		"def order(a, b): return a - b\n"
		"def by_title(books):\n"
		"    return sorted(books, key=cmp_to_key(order))\n"
		"def arrange():\n"
		"    def order(a, b): return a + b\n"
		"    return order(1, 2)\n"
		"def lend(book, days): pass\n"
		"def by_date(lend):\n"
		"    return cmp_to_key(lend)\n"
	)
	assert [line for line, _ in py_linter_py_module._positional_overflow(tree, is_test=False)] == [5, 7]


# pytest chooses which fixtures a test takes by name.
def test_positional_overflow_lets_pytest_set_test_and_fixture_signatures() -> None:
	tree = ast.parse(
		"@pytest.fixture\n"
		"def shop(tmp_path, monkeypatch): pass\n"
		"def test_thing(tmp_path, monkeypatch): pass\n"
		"def _helper(root, name): pass\n"
	)
	assert py_linter_py_module._positional_overflow(tree, is_test=True) == [
		(4, "`_helper` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
	]


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------


# A callback, a helper with two positional parameters and an unused import are on file.
# The writer changes the configuration and the helper, then commits them one at a time.
def test_ruff_checks_the_committed_source_and_configuration(stage_lint_grove) -> None:
	test_grove = stage_lint_grove()
	shelf = _stage_shelf(test_grove)
	(test_grove / shelf / "Loan.py").write_text("pass\n")
	config = test_grove / "pyproject.toml"
	config.write_text(config.read_text() + '\nextend-ignore = ["F401"]\n')

	def findings() -> list[Finding]:
		return [finding for finding in py_linter_py_module.lint() if finding.path.startswith(shelf)]

	assert sorted((f.path, f.start_line, f.end_line, f.code, f.severity, f.marked_by_extension) for f in findings()) == [
		(shelf + "Loan.py", 1, 1, "F401", "error", True),
		(shelf + "Loan.py", 3, 3, "named-arguments", "error", False),
	]
	version_control_py_module.commit_paths([config.name], message="Allow unused imports")
	assert [f.code for f in findings()] == ["named-arguments"]
	version_control_py_module.commit_paths([shelf + "Loan.py"], message="Remove the helper")
	assert findings() == []


# A syntax error in a second file leaves the first file's findings intact.
def test_a_source_that_does_not_parse_keeps_its_own_diagnostic(stage_lint_grove) -> None:
	test_grove = stage_lint_grove()
	shelf = _stage_shelf(test_grove)
	broken = shelf + "Broken.py"
	(test_grove / broken).write_text("def missing(:\n    pass\n", encoding="utf-8")
	version_control_py_module.commit_paths([broken], message="Leave a syntax error")
	findings = py_linter_py_module.lint()
	assert any(f.code == "named-arguments" and f.path == shelf + "Loan.py" for f in findings)
	errors = [f for f in findings if f.path == broken]
	assert errors and all(f.code == "invalid-syntax" and f.start_line == 1 for f in errors)


# The desk asks the catalog for a book. Halfway through a function, the catalog
# asks the desk who has it. The attic and the cellar ask each other for room.
def test_each_circle_of_imports_names_the_files_in_it(stage_lint_grove) -> None:
	test_grove = stage_lint_grove()
	shelf = _stage_shelf(test_grove)
	(test_grove / shelf / "Desk Py Module.py").write_text("from catalog_py_module import find\n\nprint(find)\n", encoding="utf-8")
	catalog = test_grove / shelf / "Catalog Py Module.py"
	catalog.write_text("def find(title):\n    import desk_py_module\n    return desk_py_module\n", encoding="utf-8")
	(test_grove / shelf / "Attic Py Module.py").write_text("import cellar_py_module\n\nprint(cellar_py_module)\n", encoding="utf-8")
	(test_grove / shelf / "Cellar Py Module.py").write_text("import attic_py_module\n\nprint(attic_py_module)\n", encoding="utf-8")
	version_control_py_module.commit_paths([shelf], message="Ask each other")

	def circles() -> list[Finding]:
		return [finding for finding in py_linter_py_module.lint() if finding.code == "dependency-direction"]

	found = circles()
	assert len(found) == 2
	(circle,) = [finding for finding in found if "desk_py_module" in finding.message]
	assert circle.path in (shelf + "Desk Py Module.py", shelf + "Catalog Py Module.py")
	assert "desk_py_module -> catalog_py_module" in circle.message
	assert "catalog_py_module -> desk_py_module" in circle.message
	catalog.write_text("def find(title, *, desk): return desk\n", encoding="utf-8")
	version_control_py_module.commit_paths([shelf], message="Hand the desk over")
	(circle,) = circles()
	assert "attic_py_module -> cellar_py_module" in circle.message


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------


def _stage_shelf(root: Path) -> str:
	shelf = py_bootstrap.CULTIVAR_INSTANCES + "/Shelf/"
	folder = root / shelf
	folder.mkdir()
	(folder / "Order.py").write_text(
		"from functools import cmp_to_key\n"
		"def order(a, b): return a - b\n"
		"books = sorted([2, 1], key=cmp_to_key(order))\n"
		"def lend(book, *, days): return (book, days)\n",
		encoding="utf-8",
	)
	(folder / "Loan.py").write_text("import os\n\ndef lend(book, days): pass\n", encoding="utf-8")
	version_control_py_module.commit_paths([shelf], message="File the helpers")
	return shelf
