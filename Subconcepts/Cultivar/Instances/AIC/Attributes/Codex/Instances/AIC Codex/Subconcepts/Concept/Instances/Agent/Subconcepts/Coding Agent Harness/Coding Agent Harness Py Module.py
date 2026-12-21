from pathlib import Path
from urllib.parse import quote

import py_bootstrap
import artifact_history_py_module
from concept_reference_py_module import CONCEPT_REFERENCE_RE, is_concept_name_shape
from mdai_file_py_module import MdaiError, MdaiFile
import py_lib_py_module


_FOLDER = Path(__file__).resolve().parent
_RELATIVE_FOLDER = _FOLDER.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
_SPEC = _FOLDER / "Coding Agent Harness.mdai"


class CodingAgentHarnessError(RuntimeError):
	pass


def supported_instances() -> dict[str, Path]:
	try:
		support = MdaiFile.from_path(_SPEC).get_mdai_heading("Support")
	except (OSError, MdaiError) as error:
		raise CodingAgentHarnessError("Cannot read `@Coding Agent Harness - Support`") from error
	instances = {}
	for name in CONCEPT_REFERENCE_RE.findall(support.mdai_heading_body_text):
		if not is_concept_name_shape(name) or name in instances:
			raise CodingAgentHarnessError(f"Invalid or repeated harness under Support: {name!r}")
		path = _FOLDER / "Instances" / name / f"{name}.mdai"
		if not path.is_file():
			raise CodingAgentHarnessError(f"`@Coding Agent Harness - Support` names a missing harness: {name}")
		instances[name] = path
	if not instances:
		raise CodingAgentHarnessError("`@Coding Agent Harness - Support` names no harnesses")
	return instances


def _default(instances: dict[str, Path]) -> Path:
	try:
		snapshot = artifact_history_py_module.snapshot()
	except (OSError, ValueError, RuntimeError) as error:
		raise CodingAgentHarnessError(f"Cannot read the committed harness settings: {error}") from error
	for name, path in instances.items():
		title = f"{name} Artifact"
		artifact = _RELATIVE_FOLDER / path.parent.relative_to(_FOLDER) / py_lib_py_module.ARTIFACTS_COLLECTOR / title / f"{title}.mdai"
		try:
			text = snapshot.read_text(artifact.as_posix())
			if text is not None and MdaiFile.from_text(text).get_mdai_heading("Default", required=False) is not None:
				return path
		except (ValueError, MdaiError) as error:
			raise CodingAgentHarnessError(f"Cannot read Default in {artifact}") from error
	raise CodingAgentHarnessError(
		"Add ## Default to the artifact of the harness that should run unattended "
		f"({', '.join(name + ' Artifact' for name in instances)}) and commit it, or name a harness for this request"
	)


def instance_path(*, preference: str | None = None) -> Path:
	instances = supported_instances()
	if preference is None:
		return _default(instances)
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
