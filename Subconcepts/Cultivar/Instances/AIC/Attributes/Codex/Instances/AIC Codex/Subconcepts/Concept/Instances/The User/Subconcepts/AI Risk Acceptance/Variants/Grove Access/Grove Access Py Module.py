from pathlib import Path

import py_bootstrap
import artifact_history_py_module
import py_lib_py_module


_FOLDER = Path(__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
_ARTIFACT = "Grove Access Artifact"
_PROBLEM = (
	"`@Grove Access`: `@The User` has not been told what `@The System` does on their `@Machine`. "
	"Tell them, as `@AI Risk Acceptance - A Point Is Raised Once` says, and commit their answer in the `@Artifact` of `@Grove Access` using `@AI Risk Acceptance File Template`."
)


def artifact_path(*, root: Path | None = None) -> Path:
	# The `@Artifact` of `@Grove Access` sits in the `Artifacts/` collector of `@Grove Access` itself,
	# so it is found from this file's folder, wherever that folder is moved.
	folder = (root or py_bootstrap.GROVE_FOLDER_ROOT) / _FOLDER
	return folder / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def problems() -> list[str]:
	if py_lib_py_module.is_work_grove():
		return []
	if artifact_history_py_module.snapshot().read_bytes(py_lib_py_module.grove_path(artifact_path())) is not None:
		return []
	return [_PROBLEM]
