from collections.abc import Mapping
from pathlib import Path

import py_bootstrap
import artifact_history_py_module
import py_lib_py_module


_FOLDER = py_bootstrap.code_path(__file__).parent
_ARTIFACT = "User Profile Artifact"


def profile_path(*, root: Path | None = None) -> Path:
	# `@User Profile Artifact` sits in the `Artifacts/` collector of `@User Profile` itself,
	# so it is found from this file's folder, wherever that folder is moved.
	folder = (root or py_bootstrap.GROVE_FOLDER_ROOT) / _FOLDER
	return folder / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def profile_text(*, root: Path | None = None) -> str | None:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	path = profile_path(root=folder).relative_to(folder).as_posix()
	return artifact_history_py_module.snapshot(root=folder).read_text(path)


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	path = profile_path(root=root)
	if profile_text(root=root) is None:
		return "warn", f"`@{path.stem}` is unfilled; `@Set Up a Grove` fills it"
	return "ok", str(path)
