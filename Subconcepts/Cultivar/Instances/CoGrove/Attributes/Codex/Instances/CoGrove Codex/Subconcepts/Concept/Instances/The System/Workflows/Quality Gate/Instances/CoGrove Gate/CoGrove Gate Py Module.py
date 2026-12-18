import functools
import re
from pathlib import Path

import py_bootstrap

import check_for_forbidden_words_py_module
import concept_reference_py_module
import mdai_file_py_module
import system_probe_py_module
import py_lib_py_module
import quality_gate_py_module
import sync_probe_caches_py_module
import version_control_py_module


_GROVE_FOLDER_ROOT = py_bootstrap.GROVE_FOLDER_ROOT

_READ_SUFFIXES = frozenset({".mdai", *concept_reference_py_module.CODE_CONCEPT_REFERENCE_SUFFIXES})


def _declared(doc: mdai_file_py_module.MdaiFile) -> set[str]:
	mdai_body_section = doc.get_mdai_heading("Dependencies", required=False)
	if mdai_body_section is None:
		return set()
	names: set[str] = set()
	for child in mdai_body_section.mdai_headings:
		match = concept_reference_py_module.CONCEPT_REFERENCE_RE.search(child.mdai_heading)
		if match:
			names.add(concept_reference_py_module.split_stem_mdai_heading(match.group(1))[0])
	return names


def _declarations(system_probe_records: list[dict]) -> dict[str, set[str]]:
	declared: dict[str, set[str]] = {}
	for system_probe_record in system_probe_records:
		# An `@Instance` of `@Dependency` alone declares a `@Cultivar`. A `@Concept`
		# filed under `@Dependency`, as `@Grove Dependency` is, shares its parent,
		# and `@Grove Dependency Instance` sits in the `@Codex` of `@CoGrove`:
		# read as a declaration, either would replace the one of its `@Cultivar`.
		if (
			system_probe_record.get("facet") != "spec"
			or system_probe_record.get("parent_concept") != "Dependency"
			or system_probe_record.get("concept_kind") != "instance"
		):
			continue
		doc = mdai_file_py_module.MdaiFile.from_path(_GROVE_FOLDER_ROOT / system_probe_record["path"])
		declared[system_probe_record["cultivar"]] = _declared(doc)
	return declared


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
	# The `@Cultivar` of a `@Facet` holds its `@Spec`: the one whose `concept_chain` runs from `facet` to it.
	facet_cultivars: dict[str, str] = {}
	for system_probe_record in system_probe_records:
		chain = system_probe_record.get("concept_chain") or []
		if system_probe_record.get("facet") == "spec" and chain and chain[0] == "facet":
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
	try:
		text = (_GROVE_FOLDER_ROOT / rel).read_text(encoding="utf-8")
	except (UnicodeDecodeError, OSError):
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


def _silences_concept_references(rel: str) -> bool:
	# A file where no `@Concept Reference` is checked holds notes, not
	# `@Codex` truth, and a note names another `@Cultivar` without using it.
	# Either form of the directive silences each `@Concept Reference` finding.
	if not rel.endswith(mdai_file_py_module.MDAI_SUFFIX):
		return False
	try:
		text = (_GROVE_FOLDER_ROOT / rel).read_text(encoding="utf-8")
	except (UnicodeDecodeError, OSError):
		return False
	# The parse decides; the substring only spares every other file a parse.
	if "mdai-no-lint" not in text:
		return False
	document = mdai_file_py_module.MdaiFile.from_text(text)
	return document.no_lint or document.no_lint_concept_reference


def _use_findings(system_probe_records: list[dict]) -> list[quality_gate_py_module.Finding]:
	declared = _declarations(system_probe_records)
	owners = _stem_owners(system_probe_records)
	names = _programmatic_names(system_probe_records)
	name_re = _name_pattern(names)
	facet_cultivars = _facet_cultivars(system_probe_records)
	findings: list[quality_gate_py_module.Finding] = []
	for system_probe_record in system_probe_records:
		cultivar = system_probe_record.get("cultivar")
		rel = system_probe_record["path"]
		if not cultivar or Path(rel).suffix not in _READ_SUFFIXES:
			continue
		if "scratch" in (system_probe_record.get("facet_chain") or ()):
			continue
		# A `@Probe Cache Output` is the index of what `@System Probe` found,
		# generated whole: it lists each `@Cultivar` it reaches, and uses none.
		if system_probe_record.get("facet") == "probe_cache_output":
			continue
		if _silences_concept_references(rel):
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
						message=f"{cultivar} uses {peer} via {via}; declare {peer} in the `@Dependency` of {cultivar}",
					)
				)
	return findings


def _structural_findings(system_probe_records: list[dict]) -> list[quality_gate_py_module.Finding]:
	return [
		quality_gate_py_module.Finding(
			path=system_probe_record["path"],
			code="structural-error",
			message=system_probe_record["structural_error"],
		)
		for system_probe_record in system_probe_records
		if system_probe_record.get("structural_error") is not None
	]


def _stale_probe_cache_findings() -> list[quality_gate_py_module.Finding]:
	return [
		quality_gate_py_module.Finding(
			path=path,
			code="probe-cache-stale",
			message="differs from what its `@Probe Cache` renders; run `pycli sync_probe_caches_py_script`",
		)
		for path in sync_probe_caches_py_module.stale_outputs()
	]


def _forbidden_word_findings() -> list[quality_gate_py_module.Finding]:
	# `@Check for Forbidden Words - Where It Runs`: each file not yet committed,
	# as advice that never fails the check.
	return [
		quality_gate_py_module.Finding(
			path=forbidden_word["path"],
			start_line=forbidden_word["line"],
			end_line=forbidden_word["line"],
			code="forbidden-word",
			severity="warning",
			message=forbidden_word["message"],
		)
		for forbidden_word in check_for_forbidden_words_py_module.check_for_forbidden_words(
			version_control_py_module.uncommitted_paths()
		)
	]


def checks() -> list[quality_gate_py_module.Check]:
	# One probe of the `@Cultivar - Ecosystem` serves each check of a run.
	@functools.cache
	def system_probe_records() -> list[dict]:
		return system_probe_py_module.probe_system()["system_probe_records"]

	return [
		quality_gate_py_module.Check(
			name="System Probe", tier="fast", run=lambda: _structural_findings(system_probe_records())
		),
		quality_gate_py_module.Check(name="Probe Cache", tier="fast", run=_stale_probe_cache_findings),
		quality_gate_py_module.Check(
			name="Declared Use", tier="fast", run=lambda: _use_findings(system_probe_records())
		),
		quality_gate_py_module.Check(name="Forbidden Words", tier="fast", run=_forbidden_word_findings),
	]
