import ast
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import py_gate_py_module
import quality_gate_py_module
import version_control_py_module


def test_defined_names_reads_top_level_definitions_but_not_imports() -> None:
	tree = ast.parse(
		"import os\n"
		"from pathlib import Path\n"
		"LIMIT = 3\n"
		"first, second = 1, 2\n"
		"Alias: type = int\n"
		"_hidden = 0\n"
		"def run(): pass\n"
		"class Widget: pass\n"
		"try:\n"
		"    import tomllib\n"
		"    FAST = True\n"
		"except ImportError:\n"
		"    FAST = False\n"
		"if LIMIT > 2:\n"
		"    SEPARATOR = '/'\n"
		"def outer():\n"
		"    inner = 1\n"
		"obj.attr = 4\n"
	)
	assert py_gate_py_module._defined_names(tree.body) == [
		"LIMIT", "first", "second", "Alias", "_hidden", "run", "Widget",
		"FAST", "FAST", "SEPARATOR", "outer",
	]


def test_private_reaches_flags_underscore_names_on_another_py_module() -> None:
	tree = ast.parse(
		"import tick_py_module as tick\n"
		"import other_py_module\n"
		"from body_py_module import _scan, public_name\n"
		"import json\n"
		"tick._parse(1)\n"
		"tick.parse(1)\n"
		"other_py_module.__file__\n"
		"json._default_decoder\n"
	)
	assert py_gate_py_module._private_reaches(tree) == [
		(3, "imports `body_py_module._scan`, a private name of another `@Py Module`"),
		(5, "reaches `tick_py_module._parse`, a private name of another `@Py Module`"),
	]


def _shape(signature) -> tuple:
	return (
		[
			(p.name, p.positional, p.repeatable, p.required, p.type, p.default)
			for p in signature.parameters
		],
		signature.returns,
	)


def test_signatures_read_each_public_function_and_method() -> None:
	tree = ast.parse(
		"from typing import Literal, overload\n"
		"def run(path: Path, *args: str, limit: int = 3, root: 'Path | None' = None) -> dict: pass\n"
		"def quiet() -> None: pass\n"
		"def _hidden(x): pass\n"
		"class _Base:\n"
		"    def shared(self, name: str) -> 'Index': pass\n"
		"class Index(_Base):\n"
		"    @classmethod\n"
		"    def build(cls, *, mode: Literal['a', 'b'] = 'a') -> 'Index': pass\n"
		"    @staticmethod\n"
		"    def pick(value: int) -> int: pass\n"
		"    @property\n"
		"    def size(self) -> int: pass\n"
		"    @overload\n"
		"    def get(self, key: str) -> str: ...\n"
		"    def get(self, key: str, *, required: bool = True) -> str | None: pass\n"
		"    def _private(self): pass\n"
	)
	signatures = py_gate_py_module._signatures(tree)
	assert sorted(signatures) == [
		("Index", "build"), ("Index", "get"), ("Index", "pick"), ("Index", "shared"),
		("quiet",), ("run",),
	]
	assert _shape(signatures[("run",)]) == (
		[
			("path", True, False, True, "Path", None),
			("args", True, True, False, "str", None),
			("limit", False, False, False, "int", "3"),
			("root", False, False, False, "Path | None", "None"),
		],
		"dict",
	)
	assert _shape(signatures[("quiet",)]) == ([], None)
	assert _shape(signatures[("Index", "build")]) == (
		[("mode", False, False, False, "Literal['a', 'b']", "'a'")],
		"Index",
	)
	assert _shape(signatures[("Index", "pick")]) == ([("value", True, False, True, "int", None)], "int")
	assert _shape(signatures[("Index", "shared")]) == ([("name", True, False, True, "str", None)], "Index")
	assert _shape(signatures[("Index", "get")])[0][1] == ("required", False, False, False, "bool", "True")


def test_signatures_mark_dunder_methods_as_hooks_and_init_as_a_call_to_the_class() -> None:
	tree = ast.parse(
		"class Index:\n"
		"    def __init__(self, root: str) -> None: pass\n"
		"    def __len__(self) -> int: pass\n"
		"    def lookup(self, stem: str) -> str: pass\n"
	)
	signatures = py_gate_py_module._signatures(tree)
	init, length, lookup = (signatures[("Index", name)] for name in ("__init__", "__len__", "lookup"))
	assert (init.hook, init.call) == (True, "Index")
	assert (length.hook, length.call) == (True, None)
	assert (lookup.hook, lookup.call) == (False, None)


def test_named_arguments_are_written_as_keywords() -> None:
	assert py_gate_py_module._named_arguments(["limit", "root"]) == ["limit=<limit>", "root=<root>"]


def test_normalize_expression_ignores_spacing_and_quote_style() -> None:
	assert py_gate_py_module._normalize_expression('`dict[str,  "x"]`') == "dict[str, 'x']"
	assert py_gate_py_module._normalize_expression("not ( valid") == "not ( valid"


# One worker fails inside a test. The other fails in a fixture outside its test file.
def test_workers_report_each_failure_once_on_its_own_line(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
	monkeypatch.setenv("PYTEST_XDIST_AUTO_NUM_WORKERS", "2")
	(test_grove / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["Shelf"]\n')
	shelf = test_grove / "Shelf"
	shelf.mkdir()
	(shelf / "test_loan.py").write_text(
		"def test_one_is_two(worker_id):\n    assert worker_id != 'master'\n    assert 1 == 2\n"
	)
	(shelf / "conftest.py").write_text("import pytest\n@pytest.fixture\ndef book():\n    raise KeyError('book')\n")
	(shelf / "test_shelf.py").write_text("def test_reads(book):\n    pass\n")
	version_control_py_module.commit_paths(["pyproject.toml", "Shelf"], message="Stage the two failures")

	check = next(check for check in py_gate_py_module.checks() if check.name == "pytest")
	with quality_gate_py_module.checked_files() as files:
		findings = check.run(files)
	assert [(f.path, f.start_line, f.code, f.message) for f in findings] == [
		("Shelf/test_loan.py", 3, "test-failed", "test_one_is_two failed: assert 1 == 2"),
		("Shelf/test_shelf.py", 1, "test-failed", "test_reads failed in setup: KeyError: 'book'"),
	]


def test_an_error_of_collection_sits_on_its_file() -> None:
	failure = {
		"nodeid": "Shelf/Broken Test.py",
		"when": "collect",
		"path": "Shelf/Broken Test.py",
		"line": None,
		"crash_path": None,
		"crash_line": None,
		"message": "ModuleNotFoundError: No module named 'shelf'",
	}
	finding = py_gate_py_module._test_failure(failure, root=py_bootstrap.GROVE_FOLDER_ROOT)
	assert (finding.path, finding.start_line) == ("Shelf/Broken Test.py", None)
	assert finding.message == "Shelf/Broken Test.py failed in collect: ModuleNotFoundError: No module named 'shelf'"


# What `pip-audit -f json` gives: names as PEP 503 writes them.
def test_an_advisory_sits_on_the_line_of_its_package_in_the_lockfile() -> None:
	report = {
		"dependencies": [
			{"name": "anyio", "version": "4.16.0", "vulns": []},
			{
				"name": "boolean-py",
				"version": "5.0",
				"vulns": [{"id": "GHSA-xxxx-yyyy-zzzz", "fix_versions": ["5.1"], "aliases": [], "description": ""}],
			},
		],
		"fixes": [],
	}
	lock_text = "# generated\nanyio==4.16.0\nboolean.py==5.0\n"
	(finding,) = py_gate_py_module._advisory_findings(report, lock_text=lock_text)
	assert (finding.path, finding.start_line, finding.code) == ("requirements.lock", 3, "GHSA-xxxx-yyyy-zzzz")
	assert finding.message == "boolean-py 5.0: GHSA-xxxx-yyyy-zzzz (fixed in 5.1)"


def test_pytest_inspects_a_copy_of_the_installed_packages(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	package = test_grove / "node_modules/shelf/package.json"
	package.parent.mkdir(parents=True)
	package.write_text('{"name":"shelf","version":"1.0.0"}', encoding="utf-8")
	(test_grove / "node_modules/.vite").mkdir()

	def inspect(*args: str, root: Path) -> subprocess.CompletedProcess:
		assert args[0] == "pytest"
		assert not (root / "node_modules").is_symlink()
		assert not (root / "node_modules/.vite").exists()
		copy = root / package.relative_to(test_grove)
		assert copy.read_bytes() == package.read_bytes()
		assert not copy.samefile(package)
		return subprocess.CompletedProcess(args, 0)

	monkeypatch.setattr(py_gate_py_module, "_tool", inspect)
	with quality_gate_py_module.checked_files() as files:
		assert (files.root / "node_modules").is_symlink()
		assert py_gate_py_module._pytest_findings(files) == []
	assert package.is_file()


def test_the_tests_and_the_audit_are_full_and_the_rest_fast() -> None:
	assert {
		check.name: (check.tier, tuple(held.lockfile for held in check.packages)) for check in py_gate_py_module.checks()
	} == {
		"pytest": ("full", ("requirements.lock", "package-lock.json")),
		"Py Linter": ("fast", ("requirements.lock",)),
		"pip-audit": ("full", ("requirements.lock",)),
		"`@Py Module Wrapper`": ("fast", ()),
	}
