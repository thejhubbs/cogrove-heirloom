from pathlib import Path

import py_bootstrap
import py_lib_py_module


_ARTIFACT = "Grove Access Artifact"
_PROBLEM = (
	"`@Grove Access`: `@The User` has not been told what `@The System` does on their `@Machine`. "
	"Tell them, as `@AI Risk Acceptance - A Point Is Raised Once` says, and write the `@Artifact` of `@Grove Access`, as `@AI Risk Acceptance File Template` shapes it."
)


def artifact_path(*, root: Path | None = None) -> Path:
	# The `@Artifact` of `@Grove Access` sits in the `Artifacts/` collector of `@Grove Access` itself,
	# so it is found from this file's folder, wherever that folder is moved.
	folder = Path(__file__).resolve().parent
	if root is not None:
		folder = Path(root) / folder.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	return folder / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def problems() -> list[str]:
	if py_lib_py_module.is_work_grove() or artifact_path().is_file():
		return []
	return [_PROBLEM]
