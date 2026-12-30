import py_bootstrap

import command_py_module
import dependency_py_module
import heading_hook_py_module
import quality_gate_py_module
import version_control_py_module


def _errors(exc: dependency_py_module.DeclarationError, *, code: str) -> list[quality_gate_py_module.Finding]:
	return [
		quality_gate_py_module.Finding(
			path=failure.section["path"] if failure.section else py_bootstrap.code_path(__file__).as_posix(),
			start_line=failure.section.get("line") if failure.section else None,
			code=code,
			message=failure.error if failure.section else str(exc),
		)
		for failure in exc.failures
	]


def _command_findings(files: quality_gate_py_module.CheckedFiles) -> list[quality_gate_py_module.Finding]:
	problems = []
	try:
		with heading_hook_py_module.one_scan(system_probe_records=files.records):
			command_py_module.declared_commands(py_bootstrap.GROVE_FOLDER_ROOT, problems=problems)
	except dependency_py_module.DeclarationError as exc:
		return _errors(exc, code="command-declaration")
	return [
		quality_gate_py_module.Finding(path=path, start_line=line, code="command-declaration", message=detail)
		for path, line, detail in problems
	]


def _ignore_findings(files: quality_gate_py_module.CheckedFiles) -> list[quality_gate_py_module.Finding]:
	try:
		with heading_hook_py_module.one_scan(system_probe_records=files.records):
			expected = version_control_py_module.ignore_files(py_bootstrap.GROVE_FOLDER_ROOT)
	except dependency_py_module.DeclarationError as exc:
		return _errors(exc, code="ignore-declaration")
	return [
		quality_gate_py_module.Finding(
			path=name,
			code="ignore-file-stale",
			message="Run pycli install_dependencies_py_script in the author's `@Grove` and commit the updated file.",
		)
		for name in version_control_py_module.stale_ignore_files(files.root, expected=expected)
	]


def checks() -> list[quality_gate_py_module.Check]:
	return [
		quality_gate_py_module.Check(name="Ignore Files", tier="fast", run=_ignore_findings),
		quality_gate_py_module.Check(name="Command Declarations", tier="fast", run=_command_findings),
	]
