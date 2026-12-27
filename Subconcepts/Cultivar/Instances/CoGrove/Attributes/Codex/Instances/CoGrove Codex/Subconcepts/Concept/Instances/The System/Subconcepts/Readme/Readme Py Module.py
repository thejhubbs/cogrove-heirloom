import re
from urllib.parse import quote

import py_bootstrap
import concept_py_module
import concept_reference_py_module
import heading_hook_py_module
from mdai_file_py_module import MdaiFile
import py_lib_py_module


def _plant_one(plant: str) -> str:
	# Before the first clone, a reader may be able to follow links but
	# have neither repository search nor a working launcher.
	source = py_lib_py_module.CommittedFiles()
	sections = heading_hook_py_module.collect(
		"Set Up a Grove - Provides a Heading Hook - Takes Part in Grove Setup",
		shared_promise_facets_at=source.commit, root=source.root,
	)

	def link(label: str, *, path: str) -> str:
		if py_lib_py_module.is_artifact_path(path):
			raise ValueError("Setup links must be in the shared files.")
		return f"[{label}]({quote(path)})"

	def reference(match: re.Match[str]) -> str:
		# An explicit link can point outside this repository.
		if match.string[match.end():].startswith("]("):
			return match[0]
		stem, _ = concept_reference_py_module.split_stem_mdai_heading(match[1])
		path = source.named(f"{stem}.mdai").relative_to(source.root)
		return link(match[0], path=path.as_posix())

	def linked(text: str) -> str:
		return concept_reference_py_module.CONCEPT_REFERENCE_RE.sub(reference, text)

	reading = MdaiFile.read_concept_reference("Readme File Template - Setup Reading")
	parts = [link(f"`@{s['concept']}`", path=s["path"]) for s in sections]
	return "\n\n".join((
		linked(plant),
		"<details>\n<summary>Read the setup files before downloading</summary>",
		linked(reading),
		" · ".join(parts),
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
