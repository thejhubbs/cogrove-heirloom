import re
from pathlib import Path

import py_bootstrap
from mdai_file_py_module import MdaiFile


def application_path(*, declaration: MdaiFile | None = None) -> Path:
	if declaration is None:
		declaration = MdaiFile.from_stem("Grove")
	cell = declaration.get_mdai_heading("Assets Table", "Application", "Path").mdai_heading_body_text.strip()
	match = re.fullmatch(r"`/([^/\\`\r\n]+\.mdai)`", cell)
	if match is None:
		raise ValueError("Expected `/<Name>.mdai` in `@Grove - Assets Table - Application - Path`.")
	return py_bootstrap.GROVE_FOLDER_ROOT / match[1]


def render() -> str:
	path = application_path()
	spec = MdaiFile.from_path(path)
	if spec.mdai_file_title != path.stem or not spec.definition:
		raise ValueError(f"{path.name} needs the title {path.stem!r} and a definition.")
	maturity = spec.get_mdai_heading("Maturity").mdai_heading_body
	promises = spec.get_mdai_heading("Promises").mdai_heading_body
	plant = MdaiFile.read_concept_reference("Readme File Template - Format - Plant One")
	if not all(body.strip() for body in (maturity, promises, plant)):
		raise ValueError("The README needs Maturity, Promises and Plant One.")
	return "\n\n---\n\n".join((
		f"# {spec.mdai_file_title}\n\n{spec.definition}",
		f"## Maturity\n\n{maturity}",
		f"## Promises\n\n{promises}",
		f"## Plant One\n\n{plant}",
	)) + "\n"


def write() -> bool:
	path = py_bootstrap.GROVE_FOLDER_ROOT / "README.md"
	data = render().encode("utf-8")
	if path.is_symlink():
		raise ValueError("README.md must be a file in this Grove.")
	if path.exists() and path.read_bytes() == data:
		return False
	path.write_bytes(data)
	return True
