import os
import re
from pathlib import Path

import py_bootstrap

import py_lib_py_module
import version_control_py_module


_FOLDER = ".worktrees"
_WORK_GROVE_BRANCH_PREFIX = "work/"
_TRIAL_WORK_GROVE_BRANCH_PREFIX = "trial/"

# A name becomes a folder and a `@Work Grove - Branch`, and every path in the
# `@Work Grove` grows by its length.
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_NAME_LIMIT = 24


def _checked(name: str) -> str:
	if len(name) > _NAME_LIMIT or _NAME.fullmatch(name) is None:
		raise ValueError(
			f"{name!r} is not a `@Work Grove` name: lowercase letters and digits, "
			f"words joined by single hyphens, at most {_NAME_LIMIT} characters"
		)
	return name


def work_grove_folder(name: str, *, root: Path | None = None) -> Path:
	name = _checked(name)
	return py_lib_py_module.primary_grove_folder(root=root) / _FOLDER / name


def work_grove_branch(name: str) -> str:
	return _WORK_GROVE_BRANCH_PREFIX + _checked(name)


def trial_work_grove_branch(name: str) -> str:
	return _TRIAL_WORK_GROVE_BRANCH_PREFIX + _checked(name)


def is_trial_work_grove_branch(version_control_branch: str | None) -> bool:
	return version_control_branch is not None and version_control_branch.startswith(_TRIAL_WORK_GROVE_BRANCH_PREFIX)


def artifact_files(folder: Path) -> list[str]:
	return sorted(version_control_py_module.ignored_paths(
		under=py_bootstrap.CULTIVAR_INSTANCES, folder=py_lib_py_module.ARTIFACTS_COLLECTOR, root=folder
	))


def artifact_of(path: str) -> tuple[str, str]:
	# The `@Concept - Folder` holds the collector; the `@Artifact` is the
	# collector's child the file sits in.
	parts = path.split("/")
	at = parts.index(py_lib_py_module.ARTIFACTS_COLLECTOR)
	return "/".join(parts[:at]) or ".", "/".join(parts[: at + 2])


# ---------------------------------------------------------------------------
# Removing a `@Work Grove`
# ---------------------------------------------------------------------------

def inside(base: dict, *, py_script: str, root: Path | None = None) -> dict | None:
	folder = Path(base["work_grove"])
	if not any(here.resolve().is_relative_to(folder) for here in (root or py_bootstrap.GROVE_FOLDER_ROOT, Path.cwd())):
		return None
	return py_lib_py_module.refused(
		base,
		status="inside",
		reason=(
			f"This run is inside {folder}, and a removal would leave its shell in a folder that is gone. Run "
			f"`pycli -C \"{base['primary_grove_folder']}\" {py_script} {base['name']}` from a shell whose folder is outside it."
		),
	)


def left_over(base: dict, **extra: object) -> dict:
	folder = Path(base["work_grove"])
	return py_lib_py_module.refused(
		base,
		status="leftover",
		reason=(
			f"{folder} is no `@Work Grove` of the `@Grove - Primary` now, and still holds files a process kept open. "
			"Close each editor tab, terminal or program using a file or folder in it, then delete the folder."
		),
		leftover=sorted(
			(Path(parent) / name).relative_to(folder).as_posix()
			for parent, _children, names in os.walk(folder)
			for name in names
		),
		**extra,
	)
