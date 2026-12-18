from pathlib import Path
from urllib.parse import quote

import py_bootstrap
from concept_reference_py_module import CONCEPT_REFERENCE_RE, is_concept_name_shape
from mdai_file_py_module import MdaiError, MdaiFile
import py_lib_py_module


_FOLDER = Path(__file__).resolve().parent
_SPEC = _FOLDER / "Coding Agent Harness.mdai"
_ARTIFACT = "Coding Agent Harness Artifact"
_PREFERENCE = _FOLDER / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"
_INSTANCE_SUPPORT = "`@External System Wrapper - Support - Instance Supported`"


class CodingAgentHarnessError(RuntimeError):
	pass


def supported_instances() -> dict[str, Path]:
	try:
		support = MdaiFile.from_path(_SPEC).get_mdai_heading("Support")
	except (OSError, MdaiError) as error:
		raise CodingAgentHarnessError("Cannot read `@Coding Agent Harness - Support`") from error
	kind, _, declaration = support.mdai_heading_body_text.partition("\n")
	if kind != _INSTANCE_SUPPORT:
		raise CodingAgentHarnessError(f"`@Coding Agent Harness - Support` must begin with {_INSTANCE_SUPPORT}")
	instances = {}
	for name in CONCEPT_REFERENCE_RE.findall(declaration):
		if not is_concept_name_shape(name) or name in instances:
			raise CodingAgentHarnessError(f"Invalid or repeated harness under Support: {name!r}")
		path = _FOLDER / "Instances" / name / f"{name}.mdai"
		if not path.is_file():
			raise CodingAgentHarnessError(f"`@Coding Agent Harness - Support` names a missing harness: {name}")
		instances[name] = path
	if not instances:
		raise CodingAgentHarnessError("`@Coding Agent Harness - Support` names no harnesses")
	return instances


def _first_preference(instances: dict[str, Path]) -> str:
	try:
		order = MdaiFile.from_path(_PREFERENCE).get_mdai_heading("Preference")
	except (OSError, MdaiError) as error:
		raise CodingAgentHarnessError(f"Fill `@{_ARTIFACT}` or name a harness for this request") from error
	names = []
	for line in order.mdai_heading_body_text_lines:
		if not line.strip():
			continue
		number, _, entry = line.partition(". ")
		match = CONCEPT_REFERENCE_RE.fullmatch(entry.strip())
		if not number.isdecimal() or not match:
			raise CodingAgentHarnessError(f"Expected a numbered harness reference in `@{_ARTIFACT}`")
		names.append(match.group(1))
	if len(names) != len(instances) or set(names) != instances.keys():
		raise CodingAgentHarnessError(f"List each supported harness once in `@{_ARTIFACT}`: {', '.join(instances)}")
	return names[0]


def instance_path(*, preference: str | None = None) -> Path:
	instances = supported_instances()
	if preference is None:
		return instances[_first_preference(instances)]
	key = " ".join(preference.split()).casefold()
	for name, path in instances.items():
		if key in (name.casefold(), name.removesuffix(" Harness").casefold()):
			return path
	raise CodingAgentHarnessError(f"Unknown harness {preference!r}. Choose from {', '.join(instances)}")


def terminal_chat_link(prompt: str, *, preference: str | None = None) -> str | None:
	path = instance_path(preference=preference)
	if path.stem != "Claude Code Harness" or len(prompt) > 5000:
		return None
	folder = quote(str(py_bootstrap.GROVE_FOLDER_ROOT), safe="")
	return f"claude-cli://open?cwd={folder}&q={quote(prompt, safe='')}"
