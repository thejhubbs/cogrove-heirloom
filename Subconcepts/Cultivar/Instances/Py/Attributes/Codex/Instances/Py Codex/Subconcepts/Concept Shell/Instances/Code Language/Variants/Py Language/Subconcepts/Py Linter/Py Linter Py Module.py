import ast
import importlib.util
import sys

import py_bootstrap

import linter_py_module
import py_lib_py_module
from quality_gate_py_module import Finding


_SOURCES = [
	py_bootstrap.CULTIVAR_INSTANCES,
	"py_entry.py",
	"py_bootstrap.py",
	"pycli_launcher.py",
	"conftest.py",
]


def lint() -> list[Finding]:
	command = [sys.executable, "-m", "ruff", "check", "--config", "pyproject.toml", "--output-format", "json", *_SOURCES]
	findings = linter_py_module.run_linter(
		command if importlib.util.find_spec("ruff") is not None else None,
		tool="Ruff",
		dependency="requirements.lock",
		config="pyproject.toml",
		translate=_ruff_findings,
	)
	if any(finding.code in ("tool-missing", "tool-unread") for finding in findings):
		return findings
	unparsed = {finding.path for finding in findings if finding.code == "invalid-syntax"}
	for path in sorted(py_lib_py_module.git_listed_files()):
		if path.suffix != ".py" or not path.is_file():
			continue
		relative = py_lib_py_module.grove_path(path)
		if relative in unparsed:
			continue
		try:
			tree = ast.parse(path.read_text(encoding="utf-8"))
		except (OSError, SyntaxError, UnicodeError) as exc:
			findings.append(Finding(path=relative, code="source-unread", message=str(exc)))
			continue
		is_test = path.stem.endswith(" Test") or path.name == "conftest.py"
		findings.extend(
			Finding(path=relative, start_line=line, end_line=line, code="named-arguments", message=message)
			for line, message in _positional_overflow(tree, is_test=is_test)
		)
	return findings


def _ruff_findings(report: list[dict]) -> list[Finding]:
	return [
		linter_py_module.source_finding(
			entry["filename"],
			start_line=entry["location"]["row"],
			end_line=entry["end_location"]["row"],
			severity=entry.get("severity", "error"),
			code=entry["code"] or entry.get("name") or "lint",
			message=entry["message"],
		)
		for entry in report
	]


def _positional_overflow(tree: ast.Module, *, is_test: bool) -> list[tuple[int, str]]:
	# A `@Function` used as a value (passed, assigned, or stored) is a callback, and
	# a method of a class extending a base from outside the `@Grove` follows that
	# base's protocol: in both, the caller sets the signature.
	called = {id(call.func) for call in ast.walk(tree) if isinstance(call, ast.Call)}
	used_as_value = {
		node.id
		for node in ast.walk(tree)
		if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and id(node) not in called
	}
	imports = _imported_names(tree)
	owners = {
		node: cls
		for cls in ast.walk(tree)
		if isinstance(cls, ast.ClassDef)
		for node in cls.body
		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
	}
	findings: list[tuple[int, str]] = []
	for node in ast.walk(tree):
		if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
			continue
		decorators = [ast.unparse(decorator) for decorator in node.decorator_list]
		if (node.name.startswith("__") and node.name.endswith("__")) or node.name in used_as_value:
			continue
		if is_test and (node.name.startswith("test_") or any("fixture" in d for d in decorators)):
			continue
		owner = owners.get(node)
		if owner is not None and _extends_external(owner, imports=imports):
			continue
		positional = node.args.posonlyargs + node.args.args
		if owner is not None and "staticmethod" not in decorators:
			positional = positional[1:]
		count = len(positional) + (1 if node.args.vararg else 0)
		if count > 1:
			findings.append(
				(
					node.lineno,
					f"`{node.name}` takes {count} positional parameters; "
					"`@Function Standard - Named Arguments` allows one",
				)
			)
	return sorted(findings)


def _imported_names(tree: ast.Module) -> dict[str, str]:
	names: dict[str, str] = {}
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				if alias.asname:
					names[alias.asname] = alias.name
				else:
					head = alias.name.partition(".")[0]
					names[head] = head
		elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
			for alias in node.names:
				names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
	return names


def _extends_external(cls: ast.ClassDef, *, imports: dict[str, str]) -> bool:
	for base in cls.bases:
		head = ast.unparse(base).partition(".")[0]
		if head in imports and not imports[head].partition(".")[0].endswith("_py_module"):
			return True
	return False
