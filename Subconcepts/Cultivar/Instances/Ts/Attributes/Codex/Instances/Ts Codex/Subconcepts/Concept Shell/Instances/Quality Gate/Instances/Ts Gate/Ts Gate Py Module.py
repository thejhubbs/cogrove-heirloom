import dataclasses
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import py_bootstrap

from mdai_file_py_module import MdaiFile
import executable_module_wrapper_py_module
import quality_gate_py_module
import ts_linter_py_module
import ts_module_py_module
import ts_py_module


_Finding = quality_gate_py_module.Finding
_GATE_STEM = "Ts Gate"
_WAIVED_ADVISORY_TABLE = "Waived Advisory Table"
_BLOCKING_SEVERITIES = ("high", "critical")
_INSTALL_PY_SCRIPT = "install_dependencies_py_script"
# The files that answer for a tool whose run cannot be read: what installs it, and what configures it.
_PACKAGE_JSON = "package.json"
_VITEST_CONFIG = "vitest.config.ts"
_TSCONFIG = "tsconfig.json"
_SIGNATURE_READER = Path(__file__).with_name("read-signatures.mjs")


def _node_tool(name: str, *, root: Path) -> str | None:
	node_modules = root / "node_modules"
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


def _grove_path(filename: str, *, root: Path) -> str:
	path = Path(filename)
	if ".." in path.parts:
		raise ValueError(f"Path outside the checked files: {filename}")
	return path.relative_to(root).as_posix() if path.is_absolute() else path.as_posix()


def _read_json(path: Path) -> object:
	try:
		return json.loads(path.read_text(encoding="utf-8"))
	except (OSError, json.JSONDecodeError):
		return None


def _vitest_findings(files: quality_gate_py_module.CheckedFiles) -> list[_Finding]:
	vitest = _node_tool("vitest", root=files.root)
	if vitest is None:
		return _missing("vitest")
	ts_module_py_module.write_tsconfig_paths(files.root, paths=files.paths)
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
			cwd=files.root,
			stdout=sys.stderr,
			stderr=sys.stderr,
		)
		report = _read_json(report_file)
	findings = _vitest_failures(report if isinstance(report, dict) else {}, root=files.root)
	return quality_gate_py_module.tool_findings(
		findings, returncode=result.returncode, path=_VITEST_CONFIG, tool="vitest run"
	)


def _vitest_failures(report: dict, *, root: Path) -> list[_Finding]:
	findings: list[_Finding] = []
	for result in report.get("testResults", []):
		path = _grove_path(result["name"], root=root)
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


def _tsc_findings(files: quality_gate_py_module.CheckedFiles) -> list[_Finding]:
	tsc = _node_tool("tsc", root=files.root)
	if tsc is None:
		return _missing("tsc")
	ts_module_py_module.write_tsconfig_paths(files.root, paths=files.paths)
	result = subprocess.run(
		[tsc, "--pretty", "false"], cwd=files.root, capture_output=True, text=True, encoding="utf-8"
	)
	sys.stderr.write(result.stdout + result.stderr)
	return quality_gate_py_module.tool_findings(
		_tsc_diagnostics(result.stdout, root=files.root), returncode=result.returncode, path=_TSCONFIG, tool="tsc"
	)


def _tsc_diagnostics(text: str, *, root: Path) -> list[_Finding]:
	findings: list[_Finding] = []
	for line in text.splitlines():
		placed = _TSC_DIAGNOSTIC.match(line)
		unplaced = None if placed else _TSC_GLOBAL.match(line)
		if placed:
			number = int(placed["line"])
			findings.append(
				_Finding(
					path=_grove_path(placed["path"], root=root),
					start_line=number,
					end_line=number,
					severity=placed["severity"],
					code=placed["code"],
					message=placed["message"],
					marked_by_extension=True,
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


def _package_roots(files: quality_gate_py_module.CheckedFiles) -> list[Path]:
	# Only shared packages can be sent to the registry.
	return [files.root, *(
		(files.root / rel).parent for rel in sorted(files.shared)
		if rel.startswith(py_bootstrap.CULTIVAR_INSTANCES + "/") and rel.endswith("/package.json")
	)]


def _npm_audit_findings(files: quality_gate_py_module.CheckedFiles) -> list[_Finding]:
	npm = shutil.which("npm")
	if npm is None:
		return [_Finding(path=_PACKAGE_JSON, code="tool-missing", message="npm is not on PATH; install Node.js and run again")]
	(promise_facet_path,) = [rel for rel in files.shared if rel.endswith(f"/{_GATE_STEM}.mdai")]
	promise_facet = MdaiFile.from_path(files.root / promise_facet_path)
	waived = _waived_advisories(promise_facet)
	reported: set[str] = set()
	findings: list[_Finding] = []
	for root in _package_roots(files):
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
					path=manifest.relative_to(files.root).as_posix(),
					code="tool-unread",
					message=f"`npm audit` gave no report (exit {result.returncode}): {detail}",
				)
			)
			continue
		advisories = _advisories(report)
		reported |= set(advisories)
		lock_text = lock.read_text(encoding="utf-8") if lock.is_file() else ""
		answering = (lock if lock.is_file() else manifest).relative_to(files.root).as_posix()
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
	for advisory_id in sorted(waived - reported):
		row = promise_facet.get_mdai_heading(_WAIVED_ADVISORY_TABLE, advisory_id, required=False)
		line = row.line if row is not None else None
		findings.append(
			_Finding(
				path=promise_facet_path,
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


def _waived_advisories(promise_facet: MdaiFile) -> set[str]:
	mdai_table = promise_facet.mdai_table(_WAIVED_ADVISORY_TABLE, required=False)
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


def _signature_cells(wrapper: Path) -> list[tuple[str, str]]:
	# Send the compiler only the cells that can hold TypeScript.
	def cells(nodes):
		for node in nodes:
			if node.mdai_heading in ("Type", "Default"):
				yield node.mdai_heading, node.mdai_heading_body_text
			yield from cells(node.mdai_headings)

	return list(cells(MdaiFile.from_path(wrapper).mdai_body_sections))


def _ts_module_wrapper_findings(files: quality_gate_py_module.CheckedFiles) -> list[_Finding]:
	wrappers = {
		rel: rel.removesuffix(".ts") + " Wrapper.mdai"
		for rel in files.paths if rel.endswith(" Ts Module.ts")
	}
	modules = {
		rel: _signature_cells(files.root / wrapper)
		for rel, wrapper in wrappers.items() if wrapper in files.shared or wrapper in files.private
	}
	if not modules:
		return []
	if shutil.which("node") is None:
		return [_Finding(path=_PACKAGE_JSON, code="tool-missing", message="Install Node.js and run again")]
	if not (files.root / "node_modules/typescript").is_dir():
		return [_Finding(
			path=_PACKAGE_JSON, code="tool-missing",
			message=f"TypeScript is missing. Run `pycli {_INSTALL_PY_SCRIPT}`",
		)]
	try:
		report = _read_declarations(modules, root=files.root)
		return [
			finding for rel in modules
			for finding in _ts_module_findings(report[rel], ts_module=rel, wrapper=wrappers[rel], root=files.root)
		]
	except (OSError, subprocess.CalledProcessError, ValueError, TypeError, KeyError) as exc:
		return [_Finding(
			path=py_bootstrap.code_path(__file__).as_posix(), code="tool-unread",
			message=f"Cannot read TypeScript signatures. Check {_SIGNATURE_READER.name} and its output. {exc}",
		)]


def _read_declarations(modules: dict[str, list[tuple[str, str]]], *, root: Path) -> dict:
	result = subprocess.run(
		["node", str(_SIGNATURE_READER)],
		cwd=root, input=json.dumps(modules), stdout=subprocess.PIPE, text=True, encoding="utf-8", check=True,
	)
	return json.loads(result.stdout)


def _signatures(report: dict) -> dict[tuple[str, ...], executable_module_wrapper_py_module.FunctionSignature]:
	signatures = {}
	for declaration in report["signatures"]:
		entry = tuple(declaration["entry"])
		constructor = len(entry) == 2 and entry[1] == "constructor"
		signatures[entry] = executable_module_wrapper_py_module.FunctionSignature(
			parameters=tuple(
				executable_module_wrapper_py_module.FunctionParameter(**parameter)
				for parameter in declaration["parameters"]
			),
			returns=declaration["returns"],
			hook=constructor,
			call=f"new {entry[0]}" if constructor else None,
		)
	return signatures


def _ts_module_findings(report: dict, *, ts_module: str, wrapper: str, root: Path) -> list[_Finding]:
	findings = [
		_Finding(
			path=ts_module, start_line=issue["line"], end_line=issue["line"],
			code="ts-module-wrapper", message=issue["message"],
		)
		for issue in report["issues"]
	]
	if findings and "exported" not in report:
		# The parser could not read the file. A list of missing entries would be misleading.
		return findings
	ts_module_wrapper = root / wrapper
	for finding in [
		*executable_module_wrapper_py_module.public_surface_findings(ts_module_wrapper, public=report["exported"]),
		*executable_module_wrapper_py_module.signature_findings(
			ts_module_wrapper, signatures=_signatures(report),
			normalize=report["normalized"].__getitem__, named_arguments=_named_arguments,
		),
	]:
		findings.append(_Finding(
			path=wrapper, start_line=finding.line, end_line=finding.line,
			code="ts-module-wrapper", message=finding.message,
		))
	return findings


def _named_arguments(names: list[str]) -> list[str]:
	# Named arguments travel in one options object, per `@Ts File Standard - Code Shape`.
	if not names:
		return []
	members = ",\n".join(f"\t\t{name}: <{name}>" for name in names)
	return [f"{{\n{members}\n\t}}"]


def checks() -> list[quality_gate_py_module.Check]:
	return [
		quality_gate_py_module.Check(name="vitest", tier="full", run=_vitest_findings, packages=(ts_py_module.PACKAGES,)),
		quality_gate_py_module.Check(name="typecheck", tier="fast", run=_tsc_findings, packages=(ts_py_module.PACKAGES,)),
		quality_gate_py_module.Check(name="Ts Linter", tier="fast", run=ts_linter_py_module.lint, packages=(ts_py_module.PACKAGES,)),
		quality_gate_py_module.Check(name="npm audit", tier="full", run=_npm_audit_findings),
		quality_gate_py_module.Check(name="`@Ts Module Wrapper`", tier="fast", run=_ts_module_wrapper_findings, packages=(ts_py_module.PACKAGES,)),
	]
