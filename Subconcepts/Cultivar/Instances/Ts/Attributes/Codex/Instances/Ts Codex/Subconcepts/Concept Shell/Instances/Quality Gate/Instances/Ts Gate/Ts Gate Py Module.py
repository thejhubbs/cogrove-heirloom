import dataclasses
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

import py_bootstrap

from mdai_file_py_module import MdaiFile
import executable_module_wrapper_py_module
import py_lib_py_module
import quality_gate_py_module


_GROVE_FOLDER_ROOT = py_bootstrap.GROVE_FOLDER_ROOT
_Finding = quality_gate_py_module.Finding
_GATE_STEM = "Ts Gate"
_WAIVED_ADVISORY_TABLE = "Waived Advisory Table"
_BLOCKING_SEVERITIES = ("high", "critical")
_INSTALL_PY_SCRIPT = "install_dependencies_py_script"
# The files that answer for a tool whose run cannot be read: what installs it, and what configures it.
_PACKAGE_JSON = "package.json"
_VITEST_CONFIG = "vitest.config.ts"
_TSCONFIG = "tsconfig.json"
_ESLINT_CONFIG = "eslint.config.mjs"


def _node_tool(name: str) -> str | None:
	node_modules = _GROVE_FOLDER_ROOT / "node_modules"
	if not node_modules.is_dir():
		return None
	return shutil.which(name, path=str(node_modules / ".bin"))


def _missing(name: str) -> list[_Finding]:
	return [
		_Finding(
			path=_PACKAGE_JSON,
			code="tool-missing",
			message=f"node_modules/.bin holds no {name}; run `pycli {_INSTALL_PY_SCRIPT}`",
		)
	]


def _grove_path(filename: str) -> str:
	path = Path(filename)
	return py_lib_py_module.grove_path(path if path.is_absolute() else _GROVE_FOLDER_ROOT / path)


def _read_json(path: Path) -> object:
	try:
		return json.loads(path.read_text(encoding="utf-8"))
	except (OSError, json.JSONDecodeError):
		return None


def _vitest_findings() -> list[_Finding]:
	vitest = _node_tool("vitest")
	if vitest is None:
		return _missing("vitest")
	with tempfile.TemporaryDirectory() as folder:
		report_file = Path(folder) / "vitest.json"
		result = subprocess.run(
			[
				vitest,
				"run",
				"--reporter=default",
				"--reporter=json",
				f"--outputFile.json={report_file}",
				"--includeTaskLocation",
			],
			cwd=str(_GROVE_FOLDER_ROOT),
			stdout=sys.stderr,
			stderr=sys.stderr,
		)
		report = _read_json(report_file)
	findings = _vitest_failures(report if isinstance(report, dict) else {})
	return quality_gate_py_module.tool_findings(
		findings, returncode=result.returncode, path=_VITEST_CONFIG, tool="vitest run"
	)


def _vitest_failures(report: dict) -> list[_Finding]:
	findings: list[_Finding] = []
	for result in report.get("testResults", []):
		path = _grove_path(result["name"])
		failed = [assertion for assertion in result.get("assertionResults", []) if assertion.get("status") == "failed"]
		for assertion in failed:
			said = (assertion.get("failureMessages") or [""])[0]
			# The failing line is the first frame of the stack in the test's own file, else the test itself.
			line = _stack_line(said, file=result["name"]) or (assertion.get("location") or {}).get("line")
			findings.append(
				_Finding(
					path=path,
					start_line=line,
					end_line=line,
					code="test-failed",
					message=f"{assertion['fullName']} failed: {said.splitlines()[0] if said else ''}",
				)
			)
		if result.get("status") == "failed" and not failed:
			findings.append(
				_Finding(path=path, code="test-failed", message=result.get("message") or "the test file failed to run")
			)
	return findings


def _stack_line(said: str, *, file: str) -> int | None:
	match = re.search(re.escape(file) + r":(\d+):\d+", said)
	return int(match.group(1)) if match else None


_TSC_DIAGNOSTIC = re.compile(
	r"^(?P<path>.+?)\((?P<line>\d+),(?P<column>\d+)\): (?P<severity>error|warning) (?P<code>TS\d+): (?P<message>.*)$"
)
_TSC_GLOBAL = re.compile(r"^(?P<severity>error|warning) (?P<code>TS\d+): (?P<message>.*)$")


def _tsc_findings() -> list[_Finding]:
	tsc = _node_tool("tsc")
	if tsc is None:
		return _missing("tsc")
	result = subprocess.run(
		[tsc, "--pretty", "false"], cwd=str(_GROVE_FOLDER_ROOT), capture_output=True, text=True, encoding="utf-8"
	)
	sys.stderr.write(result.stdout + result.stderr)
	return quality_gate_py_module.tool_findings(
		_tsc_diagnostics(result.stdout), returncode=result.returncode, path=_TSCONFIG, tool="tsc"
	)


def _tsc_diagnostics(text: str) -> list[_Finding]:
	findings: list[_Finding] = []
	for line in text.splitlines():
		placed = _TSC_DIAGNOSTIC.match(line)
		unplaced = None if placed else _TSC_GLOBAL.match(line)
		if placed:
			number = int(placed["line"])
			findings.append(
				_Finding(
					path=_grove_path(placed["path"]),
					start_line=number,
					end_line=number,
					severity=placed["severity"],
					code=placed["code"],
					message=placed["message"],
				)
			)
		elif unplaced:
			findings.append(
				_Finding(path=_TSCONFIG, severity=unplaced["severity"], code=unplaced["code"], message=unplaced["message"])
			)
		elif line.startswith(" ") and findings:
			# tsc indents each further line of the message before it.
			findings[-1] = dataclasses.replace(findings[-1], message=f"{findings[-1].message}\n{line.strip()}")
	return findings


def _eslint_findings() -> list[_Finding]:
	eslint = _node_tool("eslint")
	if eslint is None:
		return _missing("eslint")
	with tempfile.TemporaryDirectory() as folder:
		report_file = Path(folder) / "eslint.json"
		result = subprocess.run(
			[eslint, "-f", "json", "-o", str(report_file), py_bootstrap.CULTIVAR_INSTANCES],
			cwd=str(_GROVE_FOLDER_ROOT),
			stdout=sys.stderr,
			stderr=sys.stderr,
		)
		report = _read_json(report_file)
	findings = [
		_eslint_finding(message, file=file["filePath"])
		for file in (report if isinstance(report, list) else [])
		for message in file.get("messages", [])
	]
	return quality_gate_py_module.tool_findings(
		findings, returncode=result.returncode, path=_ESLINT_CONFIG, tool=f"eslint {py_bootstrap.CULTIVAR_INSTANCES}"
	)


def _eslint_finding(message: dict, *, file: str) -> _Finding:
	return _Finding(
		path=_grove_path(file),
		start_line=message.get("line"),
		end_line=message.get("endLine") or message.get("line"),
		# ESLint gives 1 for a warning and 2 for an error.
		severity="warning" if message.get("severity") == 1 else "error",
		code=message.get("ruleId") or ("parse-error" if message.get("fatal") else "eslint"),
		message=message["message"],
	)


def _package_roots() -> list[Path]:
	roots = [_GROVE_FOLDER_ROOT]
	instances = _GROVE_FOLDER_ROOT / py_bootstrap.CULTIVAR_INSTANCES
	if instances.is_dir():
		for path in instances.rglob("package.json"):
			if "node_modules" in path.parts:
				continue
			roots.append(path.parent)
	seen: set[Path] = set()
	out: list[Path] = []
	for root in roots:
		resolved = root.resolve()
		if resolved in seen:
			continue
		seen.add(resolved)
		out.append(root)
	return out


def _npm_audit_findings() -> list[_Finding]:
	npm = shutil.which("npm")
	if npm is None:
		return [_Finding(path=_PACKAGE_JSON, code="tool-missing", message="npm is not on PATH; install Node.js and run again")]
	spec = MdaiFile.from_stem(_GATE_STEM)
	waived = _waived_advisories(spec)
	reported: set[str] = set()
	findings: list[_Finding] = []
	for root in _package_roots():
		manifest = root / _PACKAGE_JSON
		lock = root / "package-lock.json"
		# Read from the report, never from the exit code: npm exits nonzero
		# on any advisory at all, a waived one included.
		result = subprocess.run([npm, "audit", "--json"], cwd=str(root), capture_output=True, text=True, encoding="utf-8")
		try:
			report = json.loads(result.stdout)
		except json.JSONDecodeError:
			report = None
		if not isinstance(report, dict) or "vulnerabilities" not in report:
			detail = "".join((result.stderr or result.stdout).strip().splitlines()[-1:])
			findings.append(
				_Finding(
					path=py_lib_py_module.grove_path(manifest),
					code="tool-unread",
					message=f"`npm audit` gave no report (exit {result.returncode}): {detail}",
				)
			)
			continue
		advisories = _advisories(report)
		reported |= set(advisories)
		lock_text = lock.read_text(encoding="utf-8") if lock.is_file() else ""
		answering = py_lib_py_module.grove_path(lock if lock.is_file() else manifest)
		for advisory_id, via in _blocking_advisories(advisories, waived=waived):
			line = _lock_line(lock_text, name=via.get("name") or "")
			findings.append(
				_Finding(
					path=answering,
					start_line=line,
					end_line=line,
					code=advisory_id,
					message=f"{via.get('severity')} in {via.get('name')}: {via.get('title')}",
				)
			)
	spec_path = py_lib_py_module.grove_path(Path(__file__).with_name(f"{_GATE_STEM}.mdai"))
	for advisory_id in sorted(waived - reported):
		row = spec.get_mdai_heading(_WAIVED_ADVISORY_TABLE, advisory_id, required=False)
		line = row.line if row is not None else None
		findings.append(
			_Finding(
				path=spec_path,
				start_line=line,
				end_line=line,
				severity="warning",
				code="advisory-waiver-stale",
				message=f"npm audit no longer reports {advisory_id}; its row can leave the {_WAIVED_ADVISORY_TABLE}",
			)
		)
	return findings


def _lock_line(lock_text: str, *, name: str) -> int | None:
	# The entry of a package installed at the top of `node_modules`.
	marker = f'"node_modules/{name}": {{'
	for number, line in enumerate(lock_text.splitlines(), start=1):
		if line.strip() == marker:
			return number
	return None


def _waived_advisories(spec: MdaiFile) -> set[str]:
	mdai_table = spec.mdai_table(_WAIVED_ADVISORY_TABLE, required=False)
	return set() if mdai_table is None else set(mdai_table.row_ids)


def _advisories(report: dict) -> dict[str, dict]:
	# An advisory is listed under every package it reaches. Its id is the
	# last part of its url, and a package named in `via` is only a carrier.
	found: dict[str, dict] = {}
	for entry in report.get("vulnerabilities", {}).values():
		for via in entry.get("via", []):
			if isinstance(via, dict) and via.get("url"):
				found[via["url"].rstrip("/").rsplit("/", 1)[-1]] = via
	return found


def _blocking_advisories(advisories: dict[str, dict], *, waived: set[str]) -> list[tuple[str, dict]]:
	return [
		(advisory_id, via)
		for advisory_id, via in sorted(advisories.items())
		if via.get("severity") in _BLOCKING_SEVERITIES and advisory_id not in waived
	]


_EXPORT_LINE = re.compile(r"^export\b.*$", re.M)
_NAMED_EXPORT = re.compile(
	r"export\s+(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
	r"(?:function\*?|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)"
)


def _ts_module_wrapper_findings() -> list[_Finding]:
	findings: list[_Finding] = []
	for path in sorted(py_lib_py_module.git_listed_files()):
		ts_module_wrapper = path.with_name(f"{path.stem} Wrapper.mdai")
		if not path.name.endswith(" Ts Module.ts") or not path.is_file() or not ts_module_wrapper.is_file():
			continue
		findings.extend(
			_ts_module_findings(
				path.read_text(encoding="utf-8"),
				ts_module=py_lib_py_module.grove_path(path),
				ts_module_wrapper=ts_module_wrapper,
			)
		)
	return findings


def _ts_module_findings(text: str, *, ts_module: str, ts_module_wrapper: Path) -> list[_Finding]:
	# A finding about an export sits on the `@Ts Module`, and one about an entry on its `@Ts Module Wrapper`.
	wrapper = str(PurePosixPath(ts_module).with_name(ts_module_wrapper.name))

	def on_module(message: str, *, line: int | None = None) -> _Finding:
		return _Finding(path=ts_module, start_line=line, end_line=line, code="ts-module-wrapper", message=message)

	def on_wrapper(finding: executable_module_wrapper_py_module.WrapperFinding) -> _Finding:
		return _Finding(
			path=wrapper, start_line=finding.line, end_line=finding.line, code="ts-module-wrapper", message=finding.message
		)

	exported: list[str] = []
	findings: list[_Finding] = []
	for match in _EXPORT_LINE.finditer(text):
		named = _NAMED_EXPORT.match(match.group(0))
		if named:
			exported.append(named.group(1))
		else:
			findings.append(
				on_module(
					f"`{match.group(0).strip()}` is not a named declaration export",
					line=text.count("\n", 0, match.start()) + 1,
				)
			)
	findings.extend(
		on_wrapper(finding)
		for finding in executable_module_wrapper_py_module.public_surface_findings(ts_module_wrapper, public=exported)
	)
	try:
		signatures = _signatures(text)
	except _SignatureError as error:
		return [*findings, on_module(f"cannot read a signature: {error}")]
	findings.extend(
		on_wrapper(finding)
		for finding in executable_module_wrapper_py_module.signature_findings(
			ts_module_wrapper, signatures=signatures, normalize=_normalize_type, named_arguments=_named_arguments
		)
	)
	return findings


def _named_arguments(names: list[str]) -> list[str]:
	# Named arguments travel in one options object, per `@Ts File Standard - Code Shape`.
	if not names:
		return []
	members = ",\n".join(f"\t\t{name}: <{name}>" for name in names)
	return [f"{{\n{members}\n\t}}"]


# Signatures are read in the shape Named Arguments allows, per
# `@Function Standard - Named Arguments`: a positional subject or
# rest parameter, then one destructured options object whose member types come
# from an inline type literal or a same-file interface or type alias.

_IDENTIFIER = r"[A-Za-z_$][\w$]*"
_EXPORT_FUNCTION = re.compile(rf"^export\s+(?:async\s+)?function\*?\s+({_IDENTIFIER})", re.M)
_EXPORT_CLASS = re.compile(rf"^export\s+(?:abstract\s+)?class\s+({_IDENTIFIER})", re.M)
_CLASS_MEMBER = re.compile(
	rf"^\t((?:(?:public|private|protected|static|async|override|readonly|abstract)\s+)*)"
	rf"(?:(get|set)\s+)?(#?{_IDENTIFIER})\s*(?=[<(])",
	re.M,
)
_CLOSERS = {"(": ")", "[": "]", "{": "}", "<": ">"}


class _SignatureError(Exception):
	pass


def _blank_comments(text: str) -> str:
	# Each `@Comment` becomes spaces so every index still points at the same source.
	out = list(text)
	i = 0
	quote: str | None = None
	while i < len(text):
		char = text[i]
		if quote is not None:
			if char == "\\":
				i += 2
				continue
			if char == quote:
				quote = None
		elif char in "\"'`":
			quote = char
		elif text.startswith("//", i):
			end = text.find("\n", i)
			end = len(text) if end == -1 else end
			out[i:end] = " " * (end - i)
			i = end
			continue
		elif text.startswith("/*", i):
			end = text.find("*/", i + 2)
			end = len(text) if end == -1 else end + 2
			out[i:end] = [c if c == "\n" else " " for c in text[i:end]]
			i = end
			continue
		i += 1
	return "".join(out)


def _matching(text: str, *, start: int) -> int:
	# The index just past the bracket that closes the one at `start`.
	depth = 0
	quote: str | None = None
	i = start
	while i < len(text):
		char = text[i]
		if quote is not None:
			if char == "\\":
				i += 2
				continue
			if char == quote:
				quote = None
		elif char in "\"'`":
			quote = char
		elif char in "([{<":
			depth += 1
		elif char in ")]}>" and not (char == ">" and text[i - 1] == "="):
			depth -= 1
			if depth == 0:
				return i + 1
		i += 1
	raise _SignatureError(f"unclosed `{text[start]}` at offset {start}")


def _split_top(text: str, *, separators: str) -> list[str]:
	parts: list[str] = []
	depth = 0
	quote: str | None = None
	current: list[str] = []
	for i, char in enumerate(text):
		if quote is not None:
			if char == quote and text[i - 1] != "\\":
				quote = None
		elif char in "\"'`":
			quote = char
		elif char in "([{<":
			depth += 1
		elif char in ")]}>" and not (char == ">" and text[i - 1] == "="):
			depth -= 1
		elif depth == 0 and char in separators:
			parts.append("".join(current))
			current = []
			continue
		current.append(char)
	parts.append("".join(current))
	return [part.strip() for part in parts if part.strip()]


def _split_once(text: str, *, separator: str) -> tuple[str, str | None]:
	# Split at the first top-level separator; `=` skips `=>`, `==`, and `!=`.
	depth = 0
	quote: str | None = None
	for i, char in enumerate(text):
		if quote is not None:
			if char == quote:
				quote = None
		elif char in "\"'`":
			quote = char
		elif char in "([{<":
			depth += 1
		elif char in ")]}>" and not (char == ">" and text[i - 1] == "="):
			depth -= 1
		elif depth == 0 and char == separator:
			after = text[i + 1 : i + 2]
			before = text[i - 1 : i]
			if separator == "=" and (after in (">", "=") or before in ("!", "<", ">", "=")):
				continue
			return text[:i].strip(), text[i + 1 :].strip()
	return text.strip(), None


def _members(type_text: str, *, text: str) -> dict[str, tuple[str, bool]]:
	# An options object's members as name -> (type, optional).
	type_text = type_text.strip()
	if not type_text.startswith("{"):
		named = re.search(
			rf"\b(?:interface\s+{re.escape(type_text)}\s*|type\s+{re.escape(type_text)}\s*=\s*)(?=\{{)",
			text,
		)
		if named is None:
			raise _SignatureError(f"options type `{type_text}` is not an inline literal or same-file type")
		start = named.end()
		type_text = text[start : _matching(text, start=start)]
	members: dict[str, tuple[str, bool]] = {}
	for member in _split_top(type_text.strip()[1:-1], separators=";,\n"):
		name, member_type = _split_once(member, separator=":")
		optional = name.endswith("?")
		members[name.rstrip("?").replace("readonly ", "").strip()] = (member_type or "", optional)
	return members


def _parameters(params_text: str, *, text: str) -> tuple[executable_module_wrapper_py_module.FunctionParameter, ...]:
	parameters: list[executable_module_wrapper_py_module.FunctionParameter] = []
	for param in _split_top(params_text, separators=","):
		if param.startswith("{"):
			pattern_end = _matching(param, start=0)
			pattern = param[:pattern_end]
			rest = param[pattern_end:].strip()
			type_text = _split_once(rest[1:], separator="=")[0] if rest.startswith(":") else None
			members = _members(type_text, text=text) if type_text else {}
			for item in _split_top(pattern[1:-1], separators=","):
				name_part, default = _split_once(item, separator="=")
				name = _split_once(name_part, separator=":")[0]
				member_type, optional = members.get(name, (None, False))
				parameters.append(
					executable_module_wrapper_py_module.FunctionParameter(
						name=name,
						required=not optional and default is None,
						type=_normalize_type(member_type) if member_type else None,
						default=_normalize_type(default) if default is not None else None,
					)
				)
			continue
		declaration, default = _split_once(param, separator="=")
		name, type_text = _split_once(declaration, separator=":")
		# A constructor parameter property keeps its modifiers off its name.
		name = re.sub(r"^(?:(?:public|private|protected|readonly|override)\s+)+", "", name)
		rest_parameter = name.startswith("...")
		optional = name.endswith("?")
		parameters.append(
			executable_module_wrapper_py_module.FunctionParameter(
				name=name.lstrip(".").rstrip("?"),
				positional=True,
				repeatable=rest_parameter,
				required=not (optional or rest_parameter or default is not None),
				type=_normalize_type(type_text) if type_text else None,
				default=_normalize_type(default) if default is not None else None,
			)
		)
	return tuple(parameters)


def _function_signature_at(stripped: str, *, start: int) -> executable_module_wrapper_py_module.FunctionSignature | None:
	# `start` sits just past the name of a `@Function`. None for an overload stub.
	i = start
	while stripped[i].isspace():
		i += 1
	if stripped[i] == "<":
		i = _matching(stripped, start=i)
	while stripped[i].isspace():
		i += 1
	if stripped[i] != "(":
		raise _SignatureError(f"no parameter list at offset {i}")
	close = _matching(stripped, start=i)
	parameters = _parameters(stripped[i + 1 : close - 1], text=stripped)
	j = close
	while j < len(stripped) and stripped[j].isspace():
		j += 1
	returns: str | None = None
	if j < len(stripped) and stripped[j] == ":":
		k = j + 1
		depth = 0
		while k < len(stripped):
			char = stripped[k]
			if char == ";" and depth == 0:
				return None
			if char == "{" and depth == 0:
				before = stripped[j + 1 : k].rstrip()
				# A `{` that follows an operator opens an object type, not the body.
				if before and before[-1] not in "|&:,(<=":
					break
				k = _matching(stripped, start=k)
				continue
			if char in "([<":
				depth += 1
			elif char in ")]>" and not (char == ">" and stripped[k - 1] == "="):
				depth -= 1
			k += 1
		returns = _normalize_type(stripped[j + 1 : k])
		j = k
	elif j < len(stripped) and stripped[j] == ";":
		return None
	if returns in ("void", None):
		returns = None
	return executable_module_wrapper_py_module.FunctionSignature(parameters=parameters, returns=returns)


def _signatures(text: str) -> dict[tuple[str, ...], executable_module_wrapper_py_module.FunctionSignature]:
	stripped = _blank_comments(text)
	signatures: dict[tuple[str, ...], executable_module_wrapper_py_module.FunctionSignature] = {}
	for match in _EXPORT_FUNCTION.finditer(stripped):
		signature = _function_signature_at(stripped, start=match.end())
		if signature is not None:
			signatures[(match.group(1),)] = signature
	for match in _EXPORT_CLASS.finditer(stripped):
		open_brace = stripped.index("{", match.end())
		body_end = _matching(stripped, start=open_brace)
		for member in _CLASS_MEMBER.finditer(stripped, open_brace, body_end):
			modifiers, accessor, name = member.group(1), member.group(2), member.group(3)
			if accessor or name.startswith(("#", "_")) or re.search(r"\b(private|protected)\b", modifiers):
				continue
			signature = _function_signature_at(stripped, start=member.end())
			if signature is None:
				continue
			if name == "constructor":
				# A caller reaches the constructor through `new`, and only when it constructs the type.
				signature = dataclasses.replace(signature, hook=True, call=f"new {match.group(1)}")
			signatures[(match.group(1), name)] = signature
	return signatures


def _normalize_type(text: str) -> str:
	# Spacing, line breaks, and trailing separators differ between a
	# `@Ts Module Wrapper` and the source; the type they spell is what must agree.
	text = re.sub(r"\s+", " ", text.strip().strip("`")).strip()
	text = re.sub(r"\s*[;,]\s*(?=[}\])>])", " ", text)
	text = re.sub(r"\s*([;,])\s*", r"\1 ", text)
	text = re.sub(r"([(\[<])\s+", r"\1", text)
	text = re.sub(r"\s+([)\]>])", r"\1", text)
	text = re.sub(r"\{\s*", "{ ", text)
	text = re.sub(r"\s*\}", " }", text)
	text = re.sub(r"\s*(\?)?:\s*", lambda m: (m.group(1) or "") + ": ", text)
	text = re.sub(r"\s*(=>|\||&)\s*", r" \1 ", text)
	return text.replace("{ }", "{}").strip()


def checks() -> list[quality_gate_py_module.Check]:
	return [
		quality_gate_py_module.Check(name="vitest", tier="full", run=_vitest_findings),
		quality_gate_py_module.Check(name="typecheck", tier="fast", run=_tsc_findings),
		quality_gate_py_module.Check(name="eslint", tier="fast", run=_eslint_findings),
		quality_gate_py_module.Check(name="npm audit", tier="full", run=_npm_audit_findings),
		quality_gate_py_module.Check(name="`@Ts Module Wrapper`", tier="fast", run=_ts_module_wrapper_findings),
	]
