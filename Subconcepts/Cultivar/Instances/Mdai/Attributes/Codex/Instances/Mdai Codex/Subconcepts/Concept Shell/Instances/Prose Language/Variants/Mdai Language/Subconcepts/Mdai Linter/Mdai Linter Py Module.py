import py_bootstrap
from quality_gate_py_module import CheckedFiles, checked_files
import concept_py_module
import concept_reference_py_module
import concept_shell_py_module
import mdai_file_py_module
import system_term_py_module


# `@Mdai Linter Py Module Wrapper`: the `@Cultivar - Ecosystem`
# orchestrator, not a second parser. One `@System Probe` run, one immutable
# `MdaiResolutionContext`, per-file `doc.lint(context=...)` on `.mdai`,
# then each backtick `@Concept Reference` in each `@Comment` and non-test string,
# then `@Mdai Linter Standard - Ecosystem Rules`.


def _system_term_findings(
	system_probe_record: dict,
	*,
	document: mdai_file_py_module.MdaiFile,
) -> list[dict]:
	if (
		system_probe_record.get("parent_concept") != "System Term"
		or system_probe_record.get("concept_kind") != "instance"
		or system_probe_record.get("facet") != "promise_facet"
	):
		return []
	return [
		{
			"code": "system-term-word-misplaced",
			"severity": "error",
			"message": problem,
			"start_line": 1,
			"end_line": 1,
		}
		for problem in system_term_py_module.read_system_term(document).problems
	]


def _finding_to_dict(finding: mdai_file_py_module.MdaiFinding) -> dict:
	return {
		"code": finding.code,
		"severity": finding.severity,
		"message": finding.message,
		"start_line": finding.span.start_line,
		"end_line": finding.span.end_line,
	}


def _inside_span(offset: int, *, spans: list[tuple[int, int]]) -> bool:
	return any(start <= offset < end for start, end in spans)


def _code_concept_reference_findings(
	text: str,
	*,
	rel: str,
	context: mdai_file_py_module.MdaiResolutionContext,
) -> list[dict]:
	# Test fixtures name stems inside strings. Each `@Comment` still counts.
	# A bare at-sign in code is not a `@Concept Reference`.
	spans = concept_reference_py_module.non_concept_reference_spans(text, rel=rel)
	findings: list[dict] = []
	for concept_reference in concept_reference_py_module.check_text_for_concept_references(
		text, stems=set(context.stems)
	):
		if concept_reference.status == "bare_mention":
			continue
		if concept_reference.start is not None and _inside_span(concept_reference.start, spans=spans):
			continue
		findings.extend(
			_finding_to_dict(finding)
			for finding in mdai_file_py_module.findings_for_concept_reference(
				concept_reference, context=context
			)
		)
	return findings


def _code_concept_reference_findings_by_path(
	files: CheckedFiles,
	*,
	context: mdai_file_py_module.MdaiResolutionContext,
) -> dict[str, list[dict]]:
	grouped: dict[str, list[dict]] = {}
	for rel in files.paths:
		path = files.root / rel
		if path.suffix not in concept_reference_py_module.CODE_CONCEPT_REFERENCE_SUFFIXES:
			continue
		try:
			text = path.read_text(encoding="utf-8")
		except (UnicodeDecodeError, OSError) as exc:
			grouped[rel] = [{
				"code": "lint-crash",
				"severity": "error",
				"message": f"{type(exc).__name__}: {exc}",
				"start_line": 1,
				"end_line": 1,
			}]
			continue
		findings = _code_concept_reference_findings(text, rel=rel, context=context)
		if findings:
			grouped[rel] = findings
	return grouped


def lint_ecosystem(files: CheckedFiles | None = None) -> dict:
	if files is None:
		with checked_files() as chosen:
			return lint_ecosystem(chosen)

	system_probe_records = files.records
	context = mdai_file_py_module.MdaiResolutionContext.from_paths([files.root / rel for rel in files.paths])
	ecosystem = frozenset(rel for rel in files.paths if rel.startswith(py_bootstrap.CULTIVAR_INSTANCES + "/"))
	findings_by_path: dict[str, list[dict]] = {}
	for system_probe_record in system_probe_records:
		if not system_probe_record["path"].endswith(mdai_file_py_module.MDAI_SUFFIX):
			continue
		abs_path = files.root / system_probe_record["path"]
		# One file the linter cannot handle is that file's finding, not
		# the end of the lint pass over the `@Cultivar - Ecosystem`.
		try:
			document = mdai_file_py_module.MdaiFile.from_path(abs_path)
			findings = [
				_finding_to_dict(finding)
				for finding in document.lint(context=context)
			]
			if not (document.no_lint or document.no_lint_concept_reference):
				findings.extend(_system_term_findings(system_probe_record, document=document))
		except Exception as exc:
			findings = [{
				"code": "lint-crash",
				"severity": "error",
				"message": f"{type(exc).__name__}: {exc}",
				"start_line": 1,
				"end_line": 1,
			}]
		if findings:
			findings_by_path[system_probe_record["path"]] = findings

	for rel, findings in _code_concept_reference_findings_by_path(files, context=context).items():
		findings_by_path.setdefault(rel, []).extend(findings)

	return {
		"finding_count": sum(len(v) for v in findings_by_path.values()),
		"findings_by_path": findings_by_path,
		"stem_collisions": concept_reference_py_module.stem_collisions(
			system_probe_records
		),
		"hyphenated_stems": concept_reference_py_module.hyphenated_stems(
			system_probe_records
		),
		"concept_graph_problems": list(
			concept_py_module.concept_graph_problems(paths=ecosystem)
		),
		"concept_shell_problems": list(
			concept_shell_py_module.concept_shell_problems(paths=ecosystem)
		),
	}
