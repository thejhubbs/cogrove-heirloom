import re
from collections.abc import Callable
from pathlib import Path

import cogrove_py_module
import dependency_py_module
import concept_reference_py_module
import heading_hook_py_module
import mdai_file_py_module
import py_lib_py_module
import quality_gate_py_module

_READ_SUFFIXES = frozenset({".mdai", *concept_reference_py_module.CODE_CONCEPT_REFERENCE_SUFFIXES})


def _stem_owners(system_probe_records: list[dict]) -> dict[str, set[str]]:
	owners: dict[str, set[str]] = {}
	for system_probe_record in system_probe_records:
		if system_probe_record.get("cultivar"):
			stem = Path(system_probe_record["path"]).stem
			owners.setdefault(stem, set()).add(system_probe_record["cultivar"])
	return owners


def _programmatic_names(system_probe_records: list[dict]) -> dict[str, str]:
	names: dict[str, str] = {}
	for system_probe_record in system_probe_records:
		if system_probe_record.get("cultivar") and "executable_source" in (
			system_probe_record.get("facet_chain") or ()
		):
			stem = Path(system_probe_record["path"]).stem
			names[py_lib_py_module.identifier_from_concept(stem)] = system_probe_record["cultivar"]
	return names


def _facet_cultivars(system_probe_records: list[dict]) -> dict[str, str]:
	# The `@Cultivar` of a `@Facet` holds its `@Promise Facet`: the one whose `concept_chain` runs from `facet` to it.
	facet_cultivars: dict[str, str] = {}
	for system_probe_record in system_probe_records:
		chain = system_probe_record.get("concept_chain") or []
		if system_probe_record.get("facet") == "promise_facet" and chain and chain[0] == "facet":
			facet_cultivars[chain[-1]] = system_probe_record["cultivar"]
	return facet_cultivars


def _name_pattern(names: dict[str, str]) -> re.Pattern[str] | None:
	if not names:
		return None
	ordered = sorted(names, key=len, reverse=True)
	return re.compile(r"\b(" + "|".join(re.escape(name) for name in ordered) + r")\b")


def _file_uses(
	system_probe_record: dict,
	*,
	owners: dict[str, set[str]],
	names: dict[str, str],
	name_re: re.Pattern[str] | None,
	facet_cultivars: dict[str, str],
) -> list[tuple[str, int, str]]:
	uses: list[tuple[str, int, str]] = []
	rel = system_probe_record["path"]
	facet_cultivar = facet_cultivars.get(system_probe_record.get("facet") or "")
	if facet_cultivar:
		uses.append((facet_cultivar, 1, f"`@Facet` {system_probe_record['facet']}"))
	text = system_probe_record["text"]
	if text is None:
		return uses
	spans = concept_reference_py_module.non_concept_reference_spans(text, rel=rel)
	for match in concept_reference_py_module.CONCEPT_REFERENCE_RE.finditer(text):
		if any(start <= match.start() < end for start, end in spans):
			continue
		stem, _mdai_heading = concept_reference_py_module.split_stem_mdai_heading(match.group(1))
		peers = owners.get(stem, set())
		# An unknown or colliding stem is the linter's finding, not a use one.
		if len(peers) == 1:
			(peer,) = peers
			uses.append((peer, text.count("\n", 0, match.start()) + 1, f"`@{stem}`"))
	if name_re is not None:
		for match in name_re.finditer(text):
			name = match.group(1)
			uses.append((names[name], text.count("\n", 0, match.start()) + 1, f"`{name}`"))
	return uses


def _silences_concept_references(rel: str, *, text: str | None) -> bool:
	# A file where no `@Concept Reference` is checked holds notes, not
	# `@Codex` truth, and a note names another `@Cultivar` without using it.
	# Either form of the directive silences each `@Concept Reference` finding.
	if text is None or not rel.endswith(mdai_file_py_module.MDAI_SUFFIX):
		return False
	# The parse decides; the substring only spares every other file a parse.
	if "mdai-no-lint" not in text:
		return False
	document = mdai_file_py_module.MdaiFile.from_text(text)
	return document.no_lint or document.no_lint_concept_reference


def _use_findings(system_probe_records: list[dict]) -> list[quality_gate_py_module.Finding]:
	with heading_hook_py_module.one_scan(system_probe_records=system_probe_records):
		declared, problems = cogrove_py_module.declared_peers()
	owners = _stem_owners(system_probe_records)
	names = _programmatic_names(system_probe_records)
	name_re = _name_pattern(names)
	facet_cultivars = _facet_cultivars(system_probe_records)
	findings = [
		quality_gate_py_module.Finding(
			path=path, start_line=line, end_line=line, code="cultivar-declaration", message=message,
		)
		for path, line, message in problems
	]
	for system_probe_record in system_probe_records:
		cultivar = system_probe_record.get("cultivar")
		rel = system_probe_record["path"]
		if not cultivar or Path(rel).suffix not in _READ_SUFFIXES:
			continue
		if "scratch" in (system_probe_record.get("facet_chain") or ()):
			continue
		if _silences_concept_references(rel, text=system_probe_record["text"]):
			continue
		allowed = {cultivar, *declared.get(cultivar, ())}
		for peer, line, via in _file_uses(
			system_probe_record,
			owners=owners,
			names=names,
			name_re=name_re,
			facet_cultivars=facet_cultivars,
		):
			if peer not in allowed:
				findings.append(
					quality_gate_py_module.Finding(
						path=rel,
						start_line=line,
						end_line=line,
						code="undeclared-use",
						message=f"{cultivar} uses {peer} via {via}; declare `@{peer}` under Introduces CoGrove Dependencies / Cultivars on the `@Promise Facet` of {cultivar}",
					)
				)
	return findings


def _structural_findings(system_probe_records: list[dict]) -> list[quality_gate_py_module.Finding]:
	findings = [
		quality_gate_py_module.Finding(
			path=system_probe_record["path"],
			code="structural-error",
			message=system_probe_record["structural_error"],
		)
		for system_probe_record in system_probe_records
		if system_probe_record.get("structural_error") is not None
	]
	# If every named file is missing, the probe has no file to flag.
	if not any("/" not in r["path"] and r["path"].endswith(".mdai") for r in system_probe_records):
		findings.append(quality_gate_py_module.Finding(
			path=f"{py_lib_py_module.primary_grove_folder().name}.mdai",
			code="structural-error",
			message="The `@Grove` needs its own `@Promise Facet` at the `@Folder - Root`.",
		))
	return findings


def _hook_findings(
	files: quality_gate_py_module.CheckedFiles, *, problems: Callable[[], list[tuple[str, int, str]]], code: str
) -> list[quality_gate_py_module.Finding]:
	with heading_hook_py_module.one_scan(system_probe_records=files.records):
		return [
			quality_gate_py_module.Finding(path=path, start_line=line, code=code, message=message)
			for path, line, message in problems()
		]


def checks() -> list[quality_gate_py_module.Check]:
	return [
		quality_gate_py_module.Check(
			name="System Probe", tier="fast", run=lambda files: _structural_findings(files.records)
		),
		quality_gate_py_module.Check(
			name="Declared Use", tier="fast", run=lambda files: _use_findings(files.records)
		),
		quality_gate_py_module.Check(
			name="Heading Hooks", tier="fast",
			run=lambda files: _hook_findings(files, problems=heading_hook_py_module.disconnected, code="disconnected-section"),
		),
		quality_gate_py_module.Check(
			name="Dependency Declarations", tier="fast",
			run=lambda files: _hook_findings(files, problems=dependency_py_module.declaration_problems, code="dependency-declaration"),
		),
	]
