import ast

import py_gate_py_module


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
	assert py_gate_py_module._positional_overflow(tree, is_test=False) == [
		(3, "`wide` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(5, "`mixed` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(12, "`wide_method` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(15, "`pair` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
		(19, "`extra` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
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


def test_positional_overflow_lets_pytest_set_test_and_fixture_signatures() -> None:
	tree = ast.parse(
		"@pytest.fixture\n"
		"def shop(tmp_path, monkeypatch): pass\n"
		"def test_thing(tmp_path, monkeypatch): pass\n"
		"def _helper(root, name): pass\n"
	)
	assert py_gate_py_module._positional_overflow(tree, is_test=True) == [
		(4, "`_helper` takes 2 positional parameters; `@Function Standard - Named Arguments` allows one"),
	]


def test_a_test_failure_sits_on_its_failing_line_in_its_own_file() -> None:
	failure = {
		"nodeid": "Shelf/Shelf Test.py::test_one_is_two",
		"when": "call",
		"path": "Shelf/Shelf Test.py",
		"line": 5,
		"crash_path": str(py_gate_py_module._GROVE_FOLDER_ROOT / "Shelf/Shelf Test.py"),
		"crash_line": 7,
		"message": "assert 1 == 2",
	}
	finding = py_gate_py_module._test_failure(failure)
	assert (finding.path, finding.start_line, finding.code) == ("Shelf/Shelf Test.py", 7, "test-failed")
	assert finding.message == "test_one_is_two failed: assert 1 == 2"


def test_a_test_failure_raised_elsewhere_sits_on_the_test() -> None:
	failure = {
		"nodeid": "Shelf/Shelf Test.py::test_reads",
		"when": "setup",
		"path": "Shelf/Shelf Test.py",
		"line": 12,
		"crash_path": "/elsewhere/shelf_py_module.py",
		"crash_line": 40,
		"message": "KeyError: 'book'",
	}
	finding = py_gate_py_module._test_failure(failure)
	assert (finding.start_line, finding.message) == (12, "test_reads failed in setup: KeyError: 'book'")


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
	finding = py_gate_py_module._test_failure(failure)
	assert (finding.path, finding.start_line) == ("Shelf/Broken Test.py", None)
	assert finding.message == "Shelf/Broken Test.py failed in collect: ModuleNotFoundError: No module named 'shelf'"


# What `ruff check --output-format json` gives, with the paths of this `@Grove`.
def test_a_ruff_finding_keeps_its_file_lines_and_code() -> None:
	entry = {
		"code": "F401",
		"end_location": {"column": 11, "row": 1},
		"filename": str(py_gate_py_module._GROVE_FOLDER_ROOT / "Shelf/Unused Py Module.py"),
		"location": {"column": 8, "row": 1},
		"message": "`sys` imported but unused",
		"name": "unused-import",
		"severity": "error",
	}
	finding = py_gate_py_module._ruff_finding(entry)
	assert (finding.path, finding.start_line, finding.end_line, finding.code) == ("Shelf/Unused Py Module.py", 1, 1, "F401")


def test_a_ruff_syntax_error_has_a_code() -> None:
	entry = {
		"code": "invalid-syntax",
		"end_location": {"column": 1, "row": 3},
		"filename": str(py_gate_py_module._GROVE_FOLDER_ROOT / "Shelf/Bad Py Module.py"),
		"location": {"column": 1, "row": 3},
		"message": "unexpected EOF while parsing",
	}
	assert py_gate_py_module._ruff_finding(entry).code == "invalid-syntax"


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


def test_the_tests_and_the_audit_are_full_and_the_rest_fast() -> None:
	assert {check.name: check.tier for check in py_gate_py_module.checks()} == {
		"pytest": "full",
		"ruff": "fast",
		"pip-audit": "full",
		"`@Py Module Wrapper`": "fast",
		"named arguments": "fast",
	}
