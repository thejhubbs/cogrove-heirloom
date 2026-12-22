import py_bootstrap
import py_lib_py_module
from system_probe_py_module import probe_system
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
		or system_probe_record.get("facet") != "spec"
	):
		return []
	# Check the term being edited. Its words apply to other files once committed.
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
	context: mdai_file_py_module.MdaiResolutionContext,
) -> dict[str, list[dict]]:
	# Root files (`py_bootstrap.py`, `esbuild.js`, `pyproject.toml`) are
	# outside the probe. This is the same listing the renamer walks.
	grouped: dict[str, list[dict]] = {}
	for path in py_lib_py_module.listed_files():
		if path.suffix not in concept_reference_py_module.CODE_CONCEPT_REFERENCE_SUFFIXES:
			continue
		if not path.is_file():
			continue
		rel = py_lib_py_module.grove_path(path)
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


def lint_ecosystem(system_probe_records: list[dict] | None = None) -> dict:
	# One `@System Probe` run over the `@Cultivar - Ecosystem`: shared
	# by the resolution context, the per-file `doc.lint(context=...)` loop
	# below, the pass over each `@Concept Reference` in code, and the stem rules of
	# `@Mdai Linter Standard - Ecosystem Rules`, so a lint pass never re-walks the
	# `@Cultivar - Ecosystem` for stems. Unfiltered -- `@Concept Reference Standard - Resolution`
	# spans every listed file's stem, not only `.mdai` ones.
	# The document loop narrows to `.mdai`. Code suffixes are a second pass.
	if system_probe_records is None:
		system_probe_records = probe_system(on_disk=True)["system_probe_records"]

	context = mdai_file_py_module.MdaiResolutionContext.from_system_probe_records(
		system_probe_records
	)

	findings_by_path: dict[str, list[dict]] = {}
	for system_probe_record in system_probe_records:
		if not system_probe_record["path"].endswith(mdai_file_py_module.MDAI_SUFFIX):
			continue
		abs_path = py_bootstrap.GROVE_FOLDER_ROOT / system_probe_record["path"]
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

	for rel, findings in _code_concept_reference_findings_by_path(context).items():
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
			concept_py_module.concept_graph_problems()
		),
		"concept_shell_problems": list(
			concept_shell_py_module.concept_shell_problems()
		),
	}
