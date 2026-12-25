import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap

from mdai_file_py_module import MdaiFile, MdaiHeadingNode

from system_probe_py_module import translate_filter, probe_system, scan_system_probe_records
import py_lib_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

def generate_all(*, root: Path | None = None) -> dict:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	if version_control_py_module.merge_in_progress(root=folder):
		raise RuntimeError("Conclude the open merge before syncing the probe caches.")
	head = version_control_py_module.current_commit(root=folder)
	files = version_control_py_module.files_at(commit=head, root=folder)
	rendered = _committed_render(files)
	changed = {rel for rel, text in rendered.items() if files.get(rel) != text.encode("utf-8")}
	# An output has no declaration left to discover when its owner goes away.
	parent = version_control_py_module.commit_of(f"{head}^", root=folder)
	removed = set()
	if parent:
		removed = (_declared_paths(parent, root=folder) - rendered.keys()) & files.keys()
	paths = sorted(changed | removed)
	if paths:
		blocked = set(version_control_py_module.uncommitted_paths(root=folder)).intersection(paths)
		for rel in paths:
			path = folder / rel
			if rel not in files and path.exists():
				blocked.add(rel)
		if blocked:
			raise RuntimeError("Uncommitted files block the cache update: " + ", ".join(sorted(blocked)))

		# Nothing here orders two syncs that overlap. Each writes what it
		# rendered from the commit it read, so the one that commits last
		# decides each output, even when it read the older commit. The next
		# sync renders the current commit again, and `@CoGrove Gate` fails
		# on a stale output before a `@Landing`.
		head = _commit_outputs(
			{rel: rendered[rel].encode("utf-8") if rel in changed else None for rel in paths}, folder=folder
		)
	return {
		"generated_count": len(rendered),
		"output_paths": [str(folder / rel) for rel in rendered],
		"committed": bool(paths),
		"head": head,
	}


def _commit_outputs(outputs: dict[str, bytes | None], *, folder: Path) -> str:
	found = {rel: _held(folder / rel) for rel in outputs}
	try:
		for rel, data in outputs.items():
			if data is None:
				(folder / rel).unlink()
			else:
				_write_output(folder / rel, data=data)
		# This writes only the outputs. Going through the author's writeset
		# again would start another sync.
		return version_control_py_module.commit_paths(
			list(outputs), message="Generate probe cache files", root=folder
		)
	except BaseException as exc:
		left, others = _put_back(outputs, found=found, folder=folder)
		if not isinstance(exc, (OSError, ValueError, RuntimeError)):
			raise
		said = f"Could not commit the outputs: {str(exc).rstrip('.')}."
		if others:
			said += f" {', '.join(others)} changed after the sync wrote it, and that change stays with whoever made it."
		if left:
			said += (
				f" {', '.join(left)} still holds what the sync wrote. Commit it with `@Commit a Writeset`, "
				"or restore it, before syncing again."
			)
		if not others and not left:
			said += " Each output is as it was before the sync."
		elif len(others) + len(left) < len(outputs):
			said += " Every other output is as it was before the sync."
		raise RuntimeError(said) from exc


# The commit of another author can hold the index when a commit of the
# outputs fails, and for a moment afterward. Each request to take the prepared
# paths back waits this many seconds first.
_UNSTAGE_PAUSES = (0.0, 0.2, 0.5, 1.0)


def _put_back(
	outputs: dict[str, bytes | None], *, found: dict[str, bytes | None], folder: Path
) -> tuple[list[str], list[str]]:
	# A failed commit leaves each output as the sync found it, so the next
	# sync is not refused over what this one left behind. A file that holds
	# neither version belongs to whoever changed it since. Return the files
	# still holding what this sync wrote, then those holding someone else's
	# change.
	left: set[str] = set()
	others: list[str] = []
	for rel, data in outputs.items():
		path = folder / rel
		try:
			current = _held(path)
			if current == found[rel]:
				continue
			if current != data:
				others.append(rel)
			elif found[rel] is None:
				path.unlink()
			else:
				_write_output(path, data=found[rel])
		except OSError:
			left.add(rel)
	# The commit prepares each path before it commits. A path left prepared
	# would look like its author's own change to the next sync.
	for pause in _UNSTAGE_PAUSES:
		time.sleep(pause)
		with suppress(RuntimeError):
			version_control_py_module.unstage_paths(list(outputs), root=folder)
			break
	else:
		# No request got through, so a path still uncommitted may be prepared.
		held = set(version_control_py_module.uncommitted_paths(root=folder))
		left.update(held.intersection(outputs) - set(others))
	return sorted(left), others


def stale_outputs(files: dict[str, bytes] | None = None) -> list[str]:
	if files is None:
		files = version_control_py_module.files_at(commit=py_lib_py_module.CommittedFiles().commit)
	return [
		rel for rel, text in _committed_render(files).items()
		if rel not in files or files[rel].decode("utf-8").replace("\r\n", "\n") != text
	]


def _committed_render(files: dict[str, bytes]) -> dict[str, str]:
	# Use one tree for Python imports, the probe, declarations, preambles
	# and router bodies. Only the complete render crosses back to the caller.
	with TemporaryDirectory() as folder:
		for rel, data in files.items():
			path = Path(folder) / rel
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_bytes(data)
		run = subprocess.run(
			[sys.executable, "-I", "-B", "-c", _RENDER], cwd=folder, capture_output=True,
			input=json.dumps(list(files)), text=True, encoding="utf-8",
		)
		if run.returncode:
			raise RuntimeError(run.stderr.strip() or f"Cache rendering exited {run.returncode}")
		return json.loads(run.stdout)


_RENDER = """
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import py_bootstrap
import sync_probe_caches_py_module
files = {name: Path(name).read_bytes() for name in json.load(sys.stdin)}
print(json.dumps(sync_probe_caches_py_module.render_files(files)))
"""


def render_files(files: dict[str, bytes]) -> dict[str, str]:
	records = scan_system_probe_records(files=files, artifacts={})
	outputs = {}
	for declaration in discover_declarations(system_probe_records=records):
		path, text = _render_probe_cache_file(declaration_path=declaration, system_probe_records=records)
		rel = py_lib_py_module.grove_path(path)
		if rel in outputs:
			raise ValueError(f"Two declarations would write {rel}")
		outputs[rel] = text
	return outputs


def _declared_paths(commit: str, *, root: Path) -> set[str]:
	# A merge needs the names before the new generator can run.
	paths = version_control_py_module.paths_containing(
		"## Cache Declaration", commit=commit, pattern=f"{py_bootstrap.CULTIVAR_INSTANCES}/* Probe Cache.mdai", root=root,
	)
	outputs = set()
	for path in paths:
		doc = MdaiFile.from_text(version_control_py_module.text_at(path, commit=commit, root=root))
		outputs.add(_output_path(root / path, doc=doc, root=root).relative_to(root).as_posix())
	return outputs


def output_paths(*, root: Path | None = None) -> list[Path]:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	commit = version_control_py_module.current_commit(root=folder)
	return [folder / path for path in sorted(_declared_paths(commit, root=folder))]


def generated_paths(*, root: Path | None = None) -> set[str]:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	return {path.relative_to(folder).as_posix() for path in output_paths(root=folder)}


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
	if "read" in probe_kwargs:
		raise ValueError(f"{declaration_path} needs only filters. The template chooses what to read. Omit --read.")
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


def _held(path: Path) -> bytes | None:
	return path.read_bytes() if path.is_file() else None


def _write_output(path: Path, *, data: bytes) -> None:
	# Written beside its place, then moved, so no reader finds half of it.
	# A file opened this way takes the mode of any new file, so whoever can
	# read the folder can read the output. The name carries this process, so
	# two syncs never write the same one.
	path.parent.mkdir(parents=True, exist_ok=True)
	new = path.with_name(f"{path.name}.{os.getpid()}.new")
	try:
		new.write_bytes(data)
		new.replace(path)
	finally:
		new.unlink(missing_ok=True)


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

	return _DeclarationArguments(
		probe_filter=probe_filter.mdai_heading_body_text,
		template_config=template_config,
		output_path=_output_path(path, doc=doc, root=py_bootstrap.GROVE_FOLDER_ROOT),
	)


def _output_path(path: Path, *, doc: MdaiFile, root: Path) -> Path:
	field = doc.get_mdai_heading("Cache Declaration", "root_output_name", required=False)
	if field is None:
		return path.with_name(f"{path.stem} Output.mdai")
	name = field.mdai_heading_body_text
	if not name or Path(name).name != name or name in {"..", ".git"} or "\\" in name:
		raise ValueError(f"`root_output_name` {name!r} is not a bare file name in declaration file: `{path}`.")
	return root / name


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


def write_tsconfig_paths(root: Path, *, paths: Iterable[str]) -> None:
	# A save can change the paths an editor needs while a check still
	# needs the names of the commit it started from.
	suffix = " Ts Module.ts"
	modules = [
		{"path": rel, "concept": Path(rel).name.removesuffix(suffix)}
		for rel in sorted(paths)
		if rel.startswith(py_bootstrap.CULTIVAR_INSTANCES + "/") and rel.endswith(suffix)
	]
	path = root / ".cache/tsconfig.paths.json"
	data = _render_tsconfig_paths(modules, prefix="../").encode("utf-8")
	if _held(path) != data:
		_write_output(path, data=data)


def _render_tsconfig_paths(system_probe_records: list[dict], *, prefix: str = "./") -> str:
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

	# Each path starts from the folder holding the map.
	payload = {
		"compilerOptions": {
			"paths": {name: [f"{prefix}{paths[name]}"] for name in sorted(paths)},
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
