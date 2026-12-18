import ast
import copy
import dataclasses
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import py_bootstrap

import executable_module_wrapper_py_module
import py_lib_py_module
import quality_gate_py_module


_GROVE_FOLDER_ROOT = py_bootstrap.GROVE_FOLDER_ROOT
_Finding = quality_gate_py_module.Finding

_RUFF_PATHS = [
	py_bootstrap.CULTIVAR_INSTANCES,
	"py_entry.py",
	"py_bootstrap.py",
	"pycli_launcher.py",
	"conftest.py",
]
# pytest and ruff are configured there, so it answers for a run of either that cannot be read.
_PYPROJECT = "pyproject.toml"
# Every package each `@Dependency` declares, at the versions installed. pyproject.toml
# declares none, so auditing it would always pass.
_LOCKFILE = "requirements.lock"


def _tool(*args: str) -> subprocess.CompletedProcess[str]:
	# What the tool prints for people streams to stderr; what is read is written to a file.
	return subprocess.run(
		[sys.executable, "-m", *args],
		cwd=str(_GROVE_FOLDER_ROOT),
		stdout=sys.stderr,
		stderr=sys.stderr,
		text=True,
	)


def _pytest_findings() -> list[_Finding]:
	with tempfile.TemporaryDirectory() as folder:
		failures_file = Path(folder) / "failures.jsonl"
		result = _tool("pytest", "--tb=short", "-q", "--failures-file", str(failures_file))
		lines = failures_file.read_text(encoding="utf-8").splitlines() if failures_file.is_file() else []
	findings = [_test_failure(json.loads(line)) for line in lines if line.strip()]
	return quality_gate_py_module.tool_findings(
		findings, returncode=result.returncode, path=_PYPROJECT, tool="python -m pytest"
	)


def _test_failure(failure: dict) -> _Finding:
	# A failure is placed on the line that failed where that line sits in the test's own file,
	# and on the line of the test where it failed elsewhere.
	path = failure["path"]
	crash_path = failure["crash_path"]
	same_file = crash_path is not None and Path(crash_path).resolve() == (_GROVE_FOLDER_ROOT / path).resolve()
	line = failure["crash_line"] if same_file else failure["line"]
	name = failure["nodeid"].partition("::")[2] or path
	when = "" if failure["when"] == "call" else f" in {failure['when']}"
	return _Finding(
		path=path,
		start_line=line,
		end_line=line,
		code="test-failed",
		message=f"{name} failed{when}: {failure['message']}",
	)


def _ruff_findings() -> list[_Finding]:
	result = subprocess.run(
		[sys.executable, "-m", "ruff", "check", "--output-format", "json", *_RUFF_PATHS],
		cwd=str(_GROVE_FOLDER_ROOT),
		capture_output=True,
		text=True,
	)
	sys.stderr.write(result.stderr)
	try:
		reported = json.loads(result.stdout)
	except json.JSONDecodeError:
		reported = []
	findings = [_ruff_finding(entry) for entry in reported]
	return quality_gate_py_module.tool_findings(
		findings, returncode=result.returncode, path=_PYPROJECT, tool="python -m ruff check"
	)


def _ruff_finding(entry: dict) -> _Finding:
	return _Finding(
		path=_grove_path(entry["filename"]),
		start_line=entry["location"]["row"],
		end_line=entry["end_location"]["row"],
		code=entry["code"] or entry.get("name") or "ruff",
		message=entry["message"],
	)


def _grove_path(filename: str) -> str:
	path = Path(filename)
	return py_lib_py_module.grove_path(path if path.is_absolute() else _GROVE_FOLDER_ROOT / path)


def _pip_audit_findings() -> list[_Finding]:
	lock = _GROVE_FOLDER_ROOT / _LOCKFILE
	if not lock.is_file():
		return [
			_Finding(
				path=_LOCKFILE,
				code="lockfile-missing",
				message=f"{_LOCKFILE} is missing; run `pycli install_dependencies_py_script`",
			)
		]
	with tempfile.TemporaryDirectory() as folder:
		report_file = Path(folder) / "audit.json"
		result = _tool(
			"pip_audit", "-r", str(lock), "-f", "json", "-o", str(report_file), "--progress-spinner", "off"
		)
		try:
			report = json.loads(report_file.read_text(encoding="utf-8"))
		except (OSError, json.JSONDecodeError):
			report = {}
	findings = _advisory_findings(report, lock_text=lock.read_text(encoding="utf-8"))
	return quality_gate_py_module.tool_findings(
		findings, returncode=result.returncode, path=_LOCKFILE, tool="python -m pip_audit"
	)


def _advisory_findings(report: dict, *, lock_text: str) -> list[_Finding]:
	lines = _lock_lines(lock_text)
	findings: list[_Finding] = []
	for dependency in report.get("dependencies", []):
		line = lines.get(_normalized(dependency["name"]))
		for vuln in dependency.get("vulns", []):
			fixed = ", ".join(vuln.get("fix_versions") or []) or "no fixed release"
			findings.append(
				_Finding(
					path=_LOCKFILE,
					start_line=line,
					end_line=line,
					code=vuln["id"],
					message=f"{dependency['name']} {dependency['version']}: {vuln['id']} (fixed in {fixed})",
				)
			)
	return findings


def _normalized(name: str) -> str:
	# Package names compare as PEP 503 writes them, which is how pip-audit gives them.
	return re.sub(r"[-_.]+", "-", name).lower()


def _lock_lines(lock_text: str) -> dict[str, int]:
	lines: dict[str, int] = {}
	for number, line in enumerate(lock_text.splitlines(), start=1):
		name = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*==", line)
		if name:
			lines[_normalized(name.group(1))] = number
	return lines


def _py_module_wrapper_findings() -> list[_Finding]:
	findings: list[_Finding] = []
	for path in sorted(py_lib_py_module.git_listed_files()):
		if path.suffix != ".py" or not path.is_file():
			continue
		tree = ast.parse(path.read_text(encoding="utf-8"))
		py_module_wrapper = path.with_name(f"{path.stem} Wrapper.mdai")
		if path.stem.endswith(" Py Module") and py_module_wrapper.is_file():
			public = [name for name in _defined_names(tree.body) if not name.startswith("_")]
			wrapper_findings = [
				*executable_module_wrapper_py_module.public_surface_findings(py_module_wrapper, public=public),
				*executable_module_wrapper_py_module.signature_findings(
					py_module_wrapper,
					signatures=_signatures(tree),
					normalize=_normalize_expression,
					named_arguments=_named_arguments,
				),
			]
			findings.extend(
				_Finding(
					path=py_lib_py_module.grove_path(py_module_wrapper),
					start_line=finding.line,
					end_line=finding.line,
					code="py-module-wrapper",
					message=finding.message,
				)
				for finding in wrapper_findings
			)
		if not path.stem.endswith(" Test") and path.name != "conftest.py":
			findings.extend(
				_Finding(
					path=py_lib_py_module.grove_path(path),
					start_line=line,
					end_line=line,
					code="private-reach",
					message=message,
				)
				for line, message in _private_reaches(tree)
			)
	return findings


def _top_level(body: list[ast.stmt]) -> list[ast.stmt]:
	# A module-level `if` or `try` still defines module-level names.
	statements: list[ast.stmt] = []
	for node in body:
		if isinstance(node, ast.If):
			statements.extend(_top_level(node.body + node.orelse))
		elif isinstance(node, ast.Try):
			handlers = [statement for handler in node.handlers for statement in handler.body]
			statements.extend(_top_level(node.body + node.orelse + node.finalbody + handlers))
		else:
			statements.append(node)
	return statements


def _defined_names(body: list[ast.stmt]) -> list[str]:
	names: list[str] = []
	for node in _top_level(body):
		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
			names.append(node.name)
		elif isinstance(node, ast.Assign):
			for target in node.targets:
				elements = target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]
				names.extend(e.id for e in elements if isinstance(e, ast.Name))
		elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
			names.append(node.target.id)
		elif type(node).__name__ == "TypeAlias":
			names.append(node.name.id)  # type: ignore[attr-defined]
	return names


_VALUE_DECORATORS = {"property", "cached_property", "functools.cached_property"}
_OVERLOAD_DECORATORS = {"overload", "typing.overload"}


def _signatures(tree: ast.Module) -> dict[tuple[str, ...], executable_module_wrapper_py_module.FunctionSignature]:
	statements = _top_level(tree.body)
	classes = {node.name: node for node in statements if isinstance(node, ast.ClassDef)}
	signatures: dict[tuple[str, ...], executable_module_wrapper_py_module.FunctionSignature] = {}
	for node in statements:
		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
			signatures[(node.name,)] = _signature(node, bound=False)
		elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
			for name, member in _methods(node, classes=classes).items():
				decorators = _decorators(member)
				signature = _signature(member, bound="staticmethod" not in decorators)
				if name.startswith("__") and name.endswith("__"):
					# Python calls a dunder method itself; `__init__` runs when a caller calls the class.
					signature = dataclasses.replace(
						signature, hook=True, call=node.name if name == "__init__" else None
					)
				signatures[(node.name, name)] = signature
	return signatures


def _named_arguments(names: list[str]) -> list[str]:
	return [f"{name}=<{name}>" for name in names]


def _methods(
	cls: ast.ClassDef, *, classes: dict[str, ast.ClassDef]
) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
	# A class reaches the members of a base defined in the same `@Py Module`, and its
	# own definitions override them.
	methods: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
	for base in cls.bases:
		local = classes.get(ast.unparse(base))
		if local is not None:
			methods.update(_methods(local, classes=classes))
	for member in cls.body:
		if not isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) or _is_private(member.name):
			continue
		decorators = _decorators(member)
		if decorators & _OVERLOAD_DECORATORS:
			continue
		# A property reads as a value, so its entry is a Value Entry.
		if decorators & _VALUE_DECORATORS or any(d.endswith((".setter", ".deleter")) for d in decorators):
			methods.pop(member.name, None)
			continue
		methods[member.name] = member
	return methods


def _decorators(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
	return {ast.unparse(decorator) for decorator in node.decorator_list}


def _signature(
	node: ast.FunctionDef | ast.AsyncFunctionDef, *, bound: bool
) -> executable_module_wrapper_py_module.FunctionSignature:
	arguments = node.args
	ordered = arguments.posonlyargs + arguments.args
	defaults = [None] * (len(ordered) - len(arguments.defaults)) + list(arguments.defaults)
	pairs = list(zip(ordered, defaults))[1 if bound else 0 :]
	parameters = [_parameter(arg, default=default, positional=True) for arg, default in pairs]
	if arguments.vararg is not None:
		parameters.append(_parameter(arguments.vararg, default=None, positional=True, repeatable=True))
	parameters.extend(
		_parameter(arg, default=default)
		for arg, default in zip(arguments.kwonlyargs, arguments.kw_defaults)
	)
	if arguments.kwarg is not None:
		parameters.append(_parameter(arguments.kwarg, default=None, repeatable=True))
	returns = _annotation(node.returns)
	return executable_module_wrapper_py_module.FunctionSignature(
		parameters=tuple(parameters), returns=None if returns == "None" else returns
	)


def _parameter(
	arg: ast.arg,
	*,
	default: ast.expr | None,
	positional: bool = False,
	repeatable: bool = False,
) -> executable_module_wrapper_py_module.FunctionParameter:
	return executable_module_wrapper_py_module.FunctionParameter(
		name=arg.arg,
		positional=positional,
		repeatable=repeatable,
		required=default is None and not repeatable,
		type=_annotation(arg.annotation),
		default=_expression(default),
	)


def _expression(node: ast.expr | None) -> str | None:
	return None if node is None else _normalize_expression(ast.unparse(node))


def _annotation(node: ast.expr | None) -> str | None:
	return _expression(None if node is None else _Unquote().visit(copy.deepcopy(node)))


class _Unquote(ast.NodeTransformer):
	# A quoted forward reference ("MdaiHeadingNode | None") names the same type
	# as the bare one a `@Py Module Wrapper` writes. Literal's arguments are
	# values, so they keep their quotes.
	def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
		if ast.unparse(node.value).rpartition(".")[2] == "Literal":
			return node
		return self.generic_visit(node)

	def visit_Constant(self, node: ast.Constant) -> ast.AST:
		if isinstance(node.value, str):
			try:
				return self.visit(ast.parse(node.value, mode="eval").body)
			except SyntaxError:
				return node
		return node


def _normalize_expression(text: str) -> str:
	# Spacing and quote style differ between a `@Py Module Wrapper` and the
	# source; the expression they spell is what must agree.
	text = text.strip().strip("`")
	try:
		return ast.unparse(ast.parse(text, mode="eval"))
	except SyntaxError:
		return text


def _is_private(name: str) -> bool:
	return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _private_reaches(tree: ast.Module) -> list[tuple[int, str]]:
	py_modules: dict[str, str] = {}
	reaches: list[tuple[int, str]] = []
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				if alias.name.endswith("_py_module"):
					py_modules[alias.asname or alias.name] = alias.name
		elif isinstance(node, ast.ImportFrom) and (node.module or "").endswith("_py_module"):
			reaches.extend(
				(node.lineno, f"imports `{node.module}.{alias.name}`, a private name of another `@Py Module`")
				for alias in node.names
				if _is_private(alias.name)
			)
	for node in ast.walk(tree):
		if (
			isinstance(node, ast.Attribute)
			and isinstance(node.value, ast.Name)
			and node.value.id in py_modules
			and _is_private(node.attr)
		):
			reaches.append((node.lineno, f"reaches `{py_modules[node.value.id]}.{node.attr}`, a private name of another `@Py Module`"))
	return reaches


def _named_arguments_findings() -> list[_Finding]:
	findings: list[_Finding] = []
	for path in sorted(py_lib_py_module.git_listed_files()):
		if path.suffix != ".py" or not path.is_file():
			continue
		tree = ast.parse(path.read_text(encoding="utf-8"))
		is_test = path.stem.endswith(" Test") or path.name == "conftest.py"
		findings.extend(
			_Finding(
				path=py_lib_py_module.grove_path(path),
				start_line=line,
				end_line=line,
				code="named-arguments",
				message=message,
			)
			for line, message in _positional_overflow(tree, is_test=is_test)
		)
	return findings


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


def checks() -> list[quality_gate_py_module.Check]:
	return [
		quality_gate_py_module.Check(name="pytest", tier="full", run=_pytest_findings),
		quality_gate_py_module.Check(name="ruff", tier="fast", run=_ruff_findings),
		quality_gate_py_module.Check(name="pip-audit", tier="full", run=_pip_audit_findings),
		quality_gate_py_module.Check(name="`@Py Module Wrapper`", tier="fast", run=_py_module_wrapper_findings),
		quality_gate_py_module.Check(name="named arguments", tier="fast", run=_named_arguments_findings),
	]
