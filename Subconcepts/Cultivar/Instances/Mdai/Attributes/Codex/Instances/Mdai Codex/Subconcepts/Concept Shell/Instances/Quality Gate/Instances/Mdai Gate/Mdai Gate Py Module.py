import mdai_linter_py_module
import quality_gate_py_module


def _findings(payload: dict) -> list[quality_gate_py_module.Finding]:
	findings = [
		quality_gate_py_module.Finding(
			path=path,
			code=finding["code"],
			severity=finding["severity"],
			message=finding["message"],
			start_line=finding["start_line"],
			end_line=finding["end_line"],
		)
		for path, per_file in payload["findings_by_path"].items()
		for finding in per_file
	]
	# `@Mdai Linter Standard - Ecosystem Rules` are shown on each file they name,
	# with the codes `@CoGrove IDE Diagnostics` marks them by.
	for code, problems in (
		("ecosystem-stem-collision", _stem_problems(payload["stem_collisions"], collision=True)),
		("ecosystem-stem-hyphenated", _stem_problems(payload["hyphenated_stems"], collision=False)),
		("ecosystem-concept-graph", payload["concept_graph_problems"]),
		("ecosystem-concept-shell", payload["concept_shell_problems"]),
	):
		findings.extend(
			quality_gate_py_module.Finding(path=path, code=code, message=problem["sentence"])
			for problem in problems
			for path in problem["paths"]
		)
	return findings


def _stem_problems(by_stem: dict[str, dict[str, list[str]]], *, collision: bool) -> list[dict]:
	problems: list[dict] = []
	for stem, by_cultivar in by_stem.items():
		paths = [path for cultivar_paths in by_cultivar.values() for path in cultivar_paths]
		sentence = (
			f'Stem "{stem}" is shared by {len(paths)} files; a stem is unique across the `@Cultivar - Ecosystem`'
			if collision
			else f'`@Promise Facet` stem "{stem}" holds a hyphen; a `@Concept - Name` holds none'
		)
		problems.append({"sentence": sentence, "paths": paths})
	return problems


def checks() -> list[quality_gate_py_module.Check]:
	return [
		quality_gate_py_module.Check(
			name="Mdai Linter",
			tier="fast",
			run=lambda files: _findings(mdai_linter_py_module.lint_ecosystem(files)),
		)
	]
