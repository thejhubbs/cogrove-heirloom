import py_bootstrap

import dependency_py_module
import heading_hook_py_module
import quality_gate_py_module
import version_control_py_module


def _ignore_findings(files: quality_gate_py_module.CheckedFiles) -> list[quality_gate_py_module.Finding]:
	try:
		with heading_hook_py_module.one_scan(shared_files=files.shared):
			expected = version_control_py_module.ignore_files(py_bootstrap.GROVE_FOLDER_ROOT)
	except dependency_py_module.DeclarationError as exc:
		return [
			quality_gate_py_module.Finding(
				path=failure.section["path"] if failure.section else py_bootstrap.code_path(__file__).as_posix(),
				start_line=failure.section.get("line") if failure.section else None,
				code="ignore-declaration",
				message=failure.error if failure.section else str(exc),
			)
			for failure in exc.failures
		]
	return [
		quality_gate_py_module.Finding(
			path=name,
			code="ignore-file-stale",
			message="Run pycli install_dependencies_py_script in the author's `@Grove` and commit the updated file.",
		)
		for name in version_control_py_module.stale_ignore_files(files.root, expected=expected)
	]


def checks() -> list[quality_gate_py_module.Check]:
	return [quality_gate_py_module.Check(name="Ignore Files", tier="fast", run=_ignore_findings)]
