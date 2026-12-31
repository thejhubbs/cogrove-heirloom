import re
from urllib.parse import quote

import py_bootstrap
import concept_py_module
import concept_reference_py_module
import heading_hook_py_module
import command_py_module
import dependency_py_module
import machineai_py_module
from mdai_file_py_module import MdaiFile
import py_lib_py_module


def _plant_one(plant: str) -> str:
	# Before the first clone, a reader may be able to follow links but
	# have neither repository search nor a working launcher.
	source = py_lib_py_module.CommittedFiles()
	with heading_hook_py_module.one_scan(shared_files=source.read_all(), include_artifacts=False):
		sections = heading_hook_py_module.collect("Set Up a Grove - Provides a Heading Hook - Takes Part in Grove Setup")
		declared_commands = command_py_module.combined(machineai_py_module.declared_commands(source.root))
		declared_extensions = dependency_py_module.named_paths(machineai_py_module.declared_extensions(source.root))

	def link(label: str, *, path: str) -> str:
		if py_lib_py_module.is_artifact_path(path):
			raise ValueError("Setup links must be in the shared files.")
		return f"[{label}]({quote(path)})"

	def named_file(label: str, *, filename: str) -> str:
		path = source.named(filename).relative_to(source.root)
		return link(label, path=path.as_posix())

	def reference(match: re.Match[str]) -> str:
		# An explicit link can point outside this repository.
		if match.string[match.end():].startswith("]("):
			return match[0]
		stem, _ = concept_reference_py_module.split_stem_mdai_heading(match[1])
		return named_file(match[0], filename=f"{stem}.mdai")

	def linked(text: str) -> str:
		return concept_reference_py_module.CONCEPT_REFERENCE_RE.sub(reference, text)

	reading = MdaiFile.read_concept_reference("Readme File Template - Setup Reading")
	reading = re.sub(r"`([^`@\n]+\.py)`", lambda m: named_file(m[0], filename=m[1]), reading)
	commands = []
	for command in declared_commands:
		version = f" >= {command.floor}" if command.floor else ""
		where = " on " + " and ".join(linked(f"`@{system}`") for system in command.systems) if command.systems else ""
		commands.append(link(f"`{command.name}{version}`", path=command.paths[0]) + where)
	extensions = [link(f"`{name}`", path=paths[0]) for name, paths in declared_extensions.items()]
	parts = []
	for section in sections:
		links = [link(f"`@{section['concept']}`", path=section["path"])]
		for match in concept_reference_py_module.CONCEPT_REFERENCE_RE.finditer(section["answer"]):
			stem, _ = concept_reference_py_module.split_stem_mdai_heading(match[1])
			if stem.endswith(" Skill"):
				links.append(named_file(f"`@{stem}`", filename=f"{stem}.mdai"))
		parts.append("- " + " · ".join(dict.fromkeys(links)))
	return "\n\n".join((
		linked(plant),
		"<details>\n<summary>Read the setup files before downloading</summary>",
		linked(reading),
		"**Required commands**  " + " · ".join(commands),
		"**Editor extensions**  " + " · ".join(extensions),
		linked(MdaiFile.read_concept_reference("Readme File Template - Setup Sections")),
		"\n".join(parts),
		"</details>",
	))


def render() -> str:
	path = concept_py_module.grove_promise_facet()
	promise_facet = MdaiFile.from_path(path)
	if promise_facet.mdai_file_title != path.stem or not promise_facet.definition:
		raise ValueError(f"{path.name} needs the title {path.stem!r} and a definition.")
	maturity = promise_facet.get_mdai_heading("Maturity").mdai_heading_body
	promises = promise_facet.get_mdai_heading("Promises").mdai_heading_body
	plant = MdaiFile.read_concept_reference("Readme File Template - Format - Plant One")
	if not all(body.strip() for body in (maturity, promises, plant)):
		raise ValueError("The README needs Maturity, Promises and Plant One.")
	return "\n\n---\n\n".join((
		f"# {promise_facet.mdai_file_title}\n\n{promise_facet.definition}",
		f"## Maturity\n\n{maturity}",
		f"## Promises\n\n{promises}",
		f"## Plant One\n\n{_plant_one(plant)}",
	)) + "\n"


def write() -> bool:
	path = py_bootstrap.GROVE_FOLDER_ROOT / "README.md"
	data = render().encode("utf-8")
	if path.exists() and path.read_bytes() == data:
		return False
	path.write_bytes(data)
	return True
