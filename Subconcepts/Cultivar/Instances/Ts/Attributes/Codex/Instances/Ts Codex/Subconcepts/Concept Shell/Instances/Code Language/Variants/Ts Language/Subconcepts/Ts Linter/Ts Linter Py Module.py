import shutil

import py_bootstrap

import linter_py_module
from quality_gate_py_module import Finding


def lint() -> list[Finding]:
	eslint = shutil.which("eslint", path=str(py_bootstrap.GROVE_FOLDER_ROOT / "node_modules/.bin"))
	return linter_py_module.run_linter(
		[eslint, "--config", "eslint.config.mjs", "-f", "json", py_bootstrap.CULTIVAR_INSTANCES] if eslint else None,
		tool="ESLint",
		dependency="package.json",
		config="eslint.config.mjs",
		translate=_eslint_findings,
	)


def _eslint_findings(report: list[dict]) -> list[Finding]:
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
					start_line=message.get("line"),
					end_line=message.get("endLine"),
					severity={1: "warning", 2: "error"}[message["severity"]],
					code="named-arguments" if code == "cogrove/named-arguments" else code,
					message=message["message"],
				)
			)
	return findings
