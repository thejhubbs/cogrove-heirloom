from pathlib import Path

import py_bootstrap
import artifact_history_py_module
import py_lib_py_module
from mdai_file_py_module import MdaiFile, MdaiHeadingNode


_FOLDER = py_bootstrap.code_path(__file__).parent
_ARTIFACT = "Grove Access Artifact"
_PROBLEM = (
	"`@Grove Access` has no committed Reach. Explain what `@The System` does on the `@Machine` "
	"under `@AI Risk Acceptance - When to Raise a Risk`. Commit only an acceptance."
)


def artifact_path(*, root: Path | None = None) -> Path:
	# The `@Artifact` of `@Grove Access` sits in the `Artifacts/` collector of `@Grove Access` itself,
	# so it is found from this file's folder, wherever that folder is moved.
	folder = (root or py_bootstrap.GROVE_FOLDER_ROOT) / _FOLDER
	return folder / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def _has_text(heading: MdaiHeadingNode) -> bool:
	return bool(heading.mdai_heading_body_text) or any(_has_text(child) for child in heading.mdai_headings)


def problems() -> list[str]:
	if py_lib_py_module.is_work_grove():
		return []
	text = artifact_history_py_module.snapshot().read_text(py_lib_py_module.grove_path(artifact_path()))
	if text is None:
		return [_PROBLEM]
	reach = MdaiFile.from_text(text).get_mdai_heading("Reach", required=False)
	return [] if reach and _has_text(reach) else [_PROBLEM]
