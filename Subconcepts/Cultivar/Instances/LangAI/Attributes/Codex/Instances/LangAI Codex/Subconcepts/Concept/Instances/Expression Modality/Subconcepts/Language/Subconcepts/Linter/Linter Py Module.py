import json
import subprocess
import sys
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap

import py_lib_py_module
from quality_gate_py_module import Finding, tool_findings


def run_linter(
	command: list[str] | None,
	*,
	tool: str,
	dependency: str,
	config: str,
	translate: Callable[[list[dict]], list[Finding]],
) -> list[Finding]:
	with ExitStack() as cleanup:
		if command and config in command:
			try:
				source = py_lib_py_module.CommittedFiles()
				text = source.read_text(source.root / config)
				# Under the Grove so ESLint can import its packages from node_modules.
				cache = source.root / ".cache"
				cache.mkdir(exist_ok=True)
				folder = cleanup.enter_context(TemporaryDirectory(dir=cache))
				path = Path(folder) / Path(config).name
				path.write_text(text, encoding="utf-8")
				command = [str(path) if arg == config else arg for arg in command]
			except (OSError, RuntimeError, UnicodeError) as exc:
				return [Finding(path=config, code="tool-unread", message=f"Cannot prepare {config} for {tool}: {exc}")]
		try:
			if command is None:
				raise FileNotFoundError("missing installation")
			result = subprocess.run(command, cwd=py_bootstrap.GROVE_FOLDER_ROOT, stdout=subprocess.PIPE, stderr=sys.stderr)
		except OSError as exc:
			return [Finding(
				path=dependency,
				code="tool-missing",
				message=f"Cannot start {tool} ({exc}). Run `pycli install_dependencies_py_script`.",
			)]

	# A clean run has a readable report, even when the report is an empty list.
	try:
		report = json.loads(result.stdout)
		if not isinstance(report, list) or not all(isinstance(entry, dict) for entry in report):
			raise ValueError("expected a list of diagnostics")
		findings = translate(report)
	except (KeyError, TypeError, ValueError) as exc:
		return [Finding(
			path=config,
			code="tool-unread",
			message=f"Cannot read the report from {tool} (exit {result.returncode}, {exc}). Check {config} and stderr.",
		)]
	return tool_findings(findings, returncode=result.returncode, path=config, tool=tool)


def source_finding(
	filename: str,
	*,
	code: str,
	message: str,
	severity: str,
	start_line: int | None,
	end_line: int | None,
) -> Finding:
	path = Path(filename)
	if not path.name or ".." in path.parts:
		raise ValueError("invalid source path")
	if not isinstance(code, str) or not code or not isinstance(message, str) or not message:
		raise ValueError("expected a code and a message")
	if severity not in ("error", "warning"):
		raise ValueError("unknown severity")
	for line in (start_line, end_line):
		if line is not None and (type(line) is not int or line < 1):
			raise ValueError("expected a positive line number")
	if end_line is not None and (start_line is None or end_line < start_line):
		raise ValueError("invalid line range")
	return Finding(
		path=py_lib_py_module.grove_path(py_bootstrap.GROVE_FOLDER_ROOT / path),
		code=code,
		message=message,
		severity=severity,
		start_line=start_line,
		end_line=end_line or start_line,
		marked_by_extension=True,
	)
