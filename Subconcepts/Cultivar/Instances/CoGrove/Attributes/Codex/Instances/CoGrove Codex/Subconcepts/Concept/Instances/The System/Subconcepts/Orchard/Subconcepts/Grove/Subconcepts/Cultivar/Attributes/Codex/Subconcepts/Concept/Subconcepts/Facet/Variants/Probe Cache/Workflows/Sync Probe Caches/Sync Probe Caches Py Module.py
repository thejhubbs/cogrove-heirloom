import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import py_bootstrap

from mdai_file_py_module import MdaiFile, MdaiHeadingNode

from system_probe_py_module import translate_filter, probe_system, scan_system_probe_records
import py_lib_py_module
import grove_version_control_py_module
import version_control_py_module




# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------
def generate_all() -> dict:
	output_paths: list[str] = []

	for output_path, text in _render_all():
		_write_output(output_path, text=text)
		output_paths.append(output_path)

	# While a merge is open the commit path refuses. The outputs are written
	# and left for the merge to add and conclude: regenerating is how a
	# generated file's side of a merge is settled.
	committed = not version_control_py_module.merge_in_progress()
	if committed:
		grove_version_control_py_module.commit_writeset(
			output_paths,
			message="Generate probe cache files",
		)

	return {
		"generated_count": len(output_paths),
		"output_paths": [str(p) for p in output_paths],
		"committed": committed,
	}


def stale_outputs() -> list[str]:
	stale: list[str] = []
	for output_path, text in _render_all():
		if _read_output(output_path) != text:
			stale.append(py_lib_py_module.grove_path(output_path))
	return stale


def output_paths() -> list[Path]:
	# Read from the declarations alone, so it answers while an output on
	# disk holds a conflict marker that rendering would trip on.
	return [
		_parse_and_validate_declaration_file(decl_path).output_path
		for decl_path in discover_declarations()
	]


def generated_paths() -> set[str]:
	# Each output by its path from the `@Grove` `@Folder - Root`, which is how git names a
	# file. A merge asks this to tell a generated file from an authored one.
	return {py_lib_py_module.grove_path(path) for path in output_paths()}


def _render_all() -> list[tuple[Path, str]]:
	# One scan of the `@Cultivar - Ecosystem` serves every declaration; each probe below
	# filters it. A scan per declaration made a run seven scans long.
	system_probe_records = scan_system_probe_records()
	return [
		_render_probe_cache_file(
			declaration_path=decl_path, system_probe_records=system_probe_records
		)
		for decl_path in discover_declarations(system_probe_records=system_probe_records)
	]


def discover_declarations(*, system_probe_records: list[dict] | None = None) -> list[Path]:
	discovery = probe_system(facet=["probe_cache"], system_probe_records=system_probe_records)

	declaration_paths: list[Path] = []

	for r in discovery["system_probe_records"]:
		declaration_paths.append(py_bootstrap.GROVE_FOLDER_ROOT / r["path"])

	return sorted(declaration_paths)


# ---------------------------------------------------------------------------
# Single Generation
# ---------------------------------------------------------------------------
def _render_probe_cache_file(
	*,
	declaration_path: Path,
	system_probe_records: list[dict],
) -> tuple[Path, str]:
	declaration_arguments = _parse_and_validate_declaration_file(declaration_path)

	probe_filter = declaration_arguments.probe_filter
	template_config = declaration_arguments.template_config
	output_path = declaration_arguments.output_path

	# Call the probe based on the filter.
	probe_kwargs = translate_filter(probe_filter)
	probe_result = probe_system(**probe_kwargs, system_probe_records=system_probe_records)

	# An output is committed, and an `@Artifact` never is.
	system_probe_records = [
		system_probe_record
		for system_probe_record in probe_result["system_probe_records"]
		if not py_lib_py_module.is_artifact_path(system_probe_record["path"])
	]

	# A whole-file template returns the complete file. A non-`.mdai` path
	# is plain text; `MdaiFile` would wrap that text in a markdown document.
	if template_config.render_file is not None:
		return output_path, template_config.render_file(system_probe_records)

	if output_path.suffix != ".mdai":
		raise RuntimeError(
			f"{output_path.name} is not `.mdai`; a plain-text output needs a whole-file template"
		)

	template_renderer = template_config.render
	template_identity_field = template_config.identity_field
	system_probe_records.sort(key=lambda r: (r.get(template_identity_field) or "").lower())

	# Generate the `@Mdai Body` of the cache file. The boundary of the `@Mdai Preamble`
	# and the blank rhythm belong to canonical render, so the `@Mdai Body` carries the
	# `## Cache` H2 and its entries and nothing else.
	entries_lines = ["## Cache"]

	for r in system_probe_records:
		if r.get(template_identity_field):
			entries_lines.extend(template_renderer(r))

	# The output is whole-file-owned generated content: load it when it is
	# already there so its `@Mdai Preamble` survives, build it from scratch when it
	# is not.
	if output_path.exists():
		mdai_file = MdaiFile.from_path(output_path)
	else:
		mdai_file = MdaiFile.create(mdai_file_title=output_path.stem, path=output_path)

	mdai_file.set_mdai_body(entries_lines)
	return output_path, mdai_file.render()


def _read_output(path: Path) -> str | None:
	# A checkout may carry CRLF endings the renderer never produces.
	if not path.is_file():
		return None
	return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _write_output(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	tmp = path.with_name(path.name + ".tmp")
	tmp.write_bytes(text.encode("utf-8"))
	os.replace(tmp, path)


@dataclass
class _DeclarationArguments:
	probe_filter: str
	template_config: _TemplateConfig
	output_path: Path


def _parse_and_validate_declaration_file(path: Path) -> _DeclarationArguments:
	# Parse the declaration file and get the right `@Mdai Body Section`.
	doc = MdaiFile.from_path(path)

	declaration_mdai_body_section = doc.get_mdai_heading("Cache Declaration", required=False)
	if declaration_mdai_body_section is None:
		raise ValueError(f"No `## Cache Declaration` found in declaration file: `{path}`.")

	# Validate all fields are set in the declaration file. Each lookup is
	# an optional address, so a missing field reaches the diagnostic below
	# instead of raising on the way to it.
	# Probe Filter
	probe_filter = declaration_mdai_body_section.get_mdai_heading("probe_filter", required=False)
	if probe_filter is None:
		raise ValueError(f"No `probe_filter` found in declaration file: `{path}`.")

	# The Template
	entry_template = declaration_mdai_body_section.get_mdai_heading("entry_template", required=False)
	if entry_template is None:
		raise ValueError(f"No `entry_template` found in declaration file: `{path}`.")
	# Actually pull the template information from the string.
	if entry_template.mdai_heading_body_text not in _TEMPLATES:
		raise RuntimeError(
			f"Unknown template {entry_template.mdai_heading_body_text!r} in declaration file: `{path}`;"
		)
	template_config = _TEMPLATES[entry_template.mdai_heading_body_text]

	# A root output sits where the tool that reads it looks. Every other
	# `@Probe Cache Output` sits beside its declaration.
	root_output_name = declaration_mdai_body_section.get_mdai_heading("root_output_name", required=False)
	if root_output_name is None:
		output_path = path.with_name(f"{path.stem} Output.mdai")
	elif "/" in root_output_name.mdai_heading_body_text or "\\" in root_output_name.mdai_heading_body_text:
		raise ValueError(
			f"`root_output_name` {root_output_name.mdai_heading_body_text!r} is not a bare file name in declaration file: `{path}`."
		)
	else:
		output_path = py_bootstrap.GROVE_FOLDER_ROOT / root_output_name.mdai_heading_body_text

	return _DeclarationArguments(
		probe_filter=probe_filter.mdai_heading_body_text,
		template_config=template_config,
		output_path=output_path,
	)


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

def _render_definition_entry(system_probe_record: dict) -> list[str]:
	name = system_probe_record["mdai_file_title"]
	definition = system_probe_record.get("definition")
	return [f"### `@{name}`", definition or "", ""]

# An entry is an H3, so each `@Mdai Heading` of the file it carries moves down
# two levels to sit under it.
_BODY_ENTRY_SHIFT = 2

def _render_body_entry(system_probe_record: dict) -> list[str]:
	mdai_file = MdaiFile.from_path(py_bootstrap.GROVE_FOLDER_ROOT / system_probe_record["path"])
	lines = _render_definition_entry(system_probe_record)
	for mdai_body_section in mdai_file.mdai_body_sections:
		lines.extend(_shifted_mdai_heading_lines(mdai_body_section, path=system_probe_record["path"]))
	return lines

def _shifted_mdai_heading_lines(node: MdaiHeadingNode, *, path: str) -> list[str]:
	level = node.level + _BODY_ENTRY_SHIFT
	if level > 6:
		raise ValueError(
			f"`@Mdai Heading` {node.mdai_heading!r} in `{path}` is too deep to carry in a body entry."
		)
	lines = [f"{'#' * level} {node.mdai_heading}", node.mdai_heading_body_text, ""]
	for child in node.mdai_headings:
		lines.extend(_shifted_mdai_heading_lines(child, path=path))
	return lines

def _render_py_module_entry(system_probe_record: dict) -> list[str]:
	concept = system_probe_record["concept"]
	programmatic_name = py_lib_py_module.identifier_from_concept(concept) + "_py_module"
	source_path = system_probe_record["path"]

	concept_reference = f"`@{concept} Py Module Wrapper`"
	return [f"### {programmatic_name}", f"Path: `{source_path}`. {concept_reference}", ""]


def _render_py_script_entry(system_probe_record: dict) -> list[str]:
	concept = system_probe_record["concept"]
	programmatic_name = py_lib_py_module.identifier_from_concept(concept) + "_py_script"
	source_path = system_probe_record["path"]

	concept_reference = f"`@{concept} Py Script Wrapper`"
	return [f"### {programmatic_name}", f"Path: `{source_path}`. {concept_reference}", ""]


def _render_tsconfig_paths(system_probe_records: list[dict]) -> str:
	paths: dict[str, str] = {}
	for system_probe_record in system_probe_records:
		concept = system_probe_record["concept"]
		source_path = system_probe_record["path"]
		name = py_lib_py_module.identifier_from_concept(concept) + "_ts_module"
		# A JSON object keeps one path per name, so a later
		# `@System Probe - Record` would overwrite the path of an earlier one
		# with no trace. Nothing reads this file the way `py_bootstrap` reads
		# the `@Py Module Probe Cache`.
		if name in paths:
			raise RuntimeError(
				f"duplicate Programmatic Name {name!r}: {paths[name]} and {source_path}"
			)
		paths[name] = source_path

	# Each path starts with "./" because TypeScript resolves `paths` against
	# this file only when no `baseUrl` is set, and TypeScript 6 deprecates
	# `baseUrl`.
	payload = {
		"compilerOptions": {
			"paths": {name: [f"./{paths[name]}"] for name in sorted(paths)},
		},
	}
	return json.dumps(payload, indent=2) + "\n"


@dataclass
class _TemplateConfig:
	render: Callable[[dict], list[str]] | None = None
	identity_field: str | None = None
	render_file: Callable[[list[dict]], str] | None = None

_TEMPLATES: dict[str, _TemplateConfig] = {
	"definition_entry": _TemplateConfig(
		render= _render_definition_entry,
		identity_field= "mdai_file_title",
	),
	"body_entry": _TemplateConfig(
		render= _render_body_entry,
		identity_field= "mdai_file_title",
	),
	"module_entry": _TemplateConfig(
		render= _render_py_module_entry,
		identity_field= "concept",
	),
	"script_entry": _TemplateConfig(
		render= _render_py_script_entry,
		identity_field= "concept",
	),
	"tsconfig_paths": _TemplateConfig(
		render_file=_render_tsconfig_paths,
	),
}
