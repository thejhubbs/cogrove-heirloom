import shutil
from pathlib import Path

import py_bootstrap

import linter_py_module
from quality_gate_py_module import CheckedFiles, Finding, checked_files


def lint(files: CheckedFiles | None = None) -> list[Finding]:
	if files is None:
		with checked_files() as chosen:
			return lint(chosen)
	eslint = shutil.which("eslint", path=str(files.root / "node_modules/.bin"))
	return linter_py_module.run_linter(
		[eslint, "--config", "eslint.config.mjs", "-f", "json", py_bootstrap.CULTIVAR_INSTANCES] if eslint else None,
		files=files,
		tool="ESLint",
		dependency="package.json",
		config="eslint.config.mjs",
		translate=lambda report: _eslint_findings(report, root=files.root),
	)


def _eslint_findings(report: list[dict], *, root: Path | None = None) -> list[Finding]:
	findings: list[Finding] = []
	for file in report:
		path = file["filePath"]
		messages = file["messages"]
		if not isinstance(messages, list):
			raise ValueError("expected a list of diagnostics")
		for message in messages:
			code = message["ruleId"] or ("parse-error" if message.get("fatal") else "lint")
			findings.append(
				linter_py_module.source_finding(
					path,
					root=root,
					start_line=message.get("line"),
					end_line=message.get("endLine"),
					severity={1: "warning", 2: "error"}[message["severity"]],
					code="named-arguments" if code == "cogrove/named-arguments" else code,
					message=message["message"],
				)
			)
	return findings
