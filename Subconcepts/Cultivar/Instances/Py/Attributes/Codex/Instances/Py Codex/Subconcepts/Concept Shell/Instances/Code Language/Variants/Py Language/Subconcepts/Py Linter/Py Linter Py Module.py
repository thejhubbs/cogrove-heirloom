import ast
import graphlib
import importlib.util
import sys
from pathlib import Path

import py_bootstrap

import linter_py_module
import py_lib_py_module
from quality_gate_py_module import CheckedFiles, Finding, checked_files


_SOURCES = [
	py_bootstrap.CULTIVAR_INSTANCES,
	"py_entry.py",
	"py_bootstrap.py",
	"pycli_launcher.py",
	"conftest.py",
]


def lint(files: CheckedFiles | None = None) -> list[Finding]:
	if files is None:
		with checked_files() as chosen:
			return lint(chosen)
	command = [sys.executable, "-m", "ruff", "check", "--config", "pyproject.toml", "--output-format", "json", *_SOURCES]
	findings = linter_py_module.run_linter(
		command if importlib.util.find_spec("ruff") is not None else None,
		files=files,
		tool="Ruff",
		dependency="requirements.lock",
		config="pyproject.toml",
		translate=lambda report: _ruff_findings(report, root=files.root),
	)
	if any(finding.code in ("tool-missing", "tool-unread") for finding in findings):
		return findings
	unparsed = {finding.path for finding in findings if finding.code == "invalid-syntax"}
	sources: dict[str, str] = {}
	imports: dict[str, set[str]] = {}
	for relative in files.paths:
		path = files.root / relative
		if path.suffix != ".py" or relative in unparsed:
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
		module = py_lib_py_module.identifier_from_concept(path.stem)
		sources[module] = relative
		# An import inside a function counts like one at the top of the file.
		imports[module] = {name.partition(".")[0] for name in _imported_names(tree).values()}
	for circle in _circles(imports):
		message = f"{' -> '.join(circle)} is a circle of imports; `@Executable Module - Dependency Direction` says how to cut it"
		findings.append(Finding(path=sources[circle[0]], code="dependency-direction", message=message))
	return findings


def _ruff_findings(report: list[dict], *, root: Path) -> list[Finding]:
	return [
		linter_py_module.source_finding(
			entry["filename"],
			root=root,
			start_line=entry["location"]["row"],
			end_line=entry["end_location"]["row"],
			severity=entry.get("severity", "error"),
			code=entry["code"] or entry.get("name") or "lint",
			message=entry["message"],
		)
		for entry in report
	]


def _callbacks(tree: ast.Module) -> set[ast.FunctionDef | ast.AsyncFunctionDef]:
	# A use as a value (passed, assigned or stored) belongs to the declaration
	# in that scope. Only an unbound name can refer to an enclosing declaration.
	called = {call.func for call in ast.walk(tree) if isinstance(call, ast.Call)}
	callbacks: set[ast.FunctionDef | ast.AsyncFunctionDef] = set()

	def free_values(scope: ast.AST) -> set[str]:
		functions: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
		bound: set[str] = set()
		values: set[str] = set()
		nested: set[str] = set()
		pending = list(ast.iter_child_nodes(scope))
		while pending:
			node = pending.pop()
			if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
				if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
					functions.append(node)
				if not isinstance(node, ast.Lambda):
					bound.add(node.name)
				nested.update(free_values(node))
				continue
			if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
				nested.update(free_values(node))
				continue
			if isinstance(node, ast.Name):
				if isinstance(node.ctx, ast.Store):
					bound.add(node.id)
				elif isinstance(node.ctx, ast.Load) and node not in called:
					values.add(node.id)
			elif isinstance(node, ast.arg):
				bound.add(node.arg)
			elif isinstance(node, ast.alias):
				bound.add(node.asname or node.name.partition(".")[0])
			pending.extend(ast.iter_child_nodes(node))

		# A method can close over an outer function, but not the class body.
		if not isinstance(scope, ast.ClassDef):
			values.update(nested)
		callbacks.update(function for function in functions if function.name in values)
		free = values - bound
		return free | nested if isinstance(scope, ast.ClassDef) else free

	free_values(tree)
	return callbacks


def _positional_overflow(tree: ast.Module, *, is_test: bool) -> list[tuple[int, str]]:
	callbacks = _callbacks(tree)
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
		if (node.name.startswith("__") and node.name.endswith("__")) or node in callbacks:
			continue
		if is_test and (node.name.startswith("test_") or any("fixture" in d for d in decorators)):
			continue
		owner = owners.get(node)
		# The base sets the signature of a protocol method.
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


def _circles(imports: dict[str, set[str]]) -> list[list[str]]:
	circles: list[list[str]] = []
	while True:
		try:
			graphlib.TopologicalSorter(imports).prepare()
		except graphlib.CycleError as exc:
			# graphlib gives each file before the one that imports it.
			circle = exc.args[1][::-1]
			circles.append(circle)
			# With one import of this circle gone, the next circle shows.
			imports[circle[0]].remove(circle[1])
		else:
			return circles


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
