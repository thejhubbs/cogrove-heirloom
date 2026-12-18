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
	# Git ignores each `Artifacts/` collector whole, so it names the
	# collector and the walk below lists its files at any depth.
	files: list[str] = []
	listed = version_control_py_module.run_git(
		"ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z",
		"--", py_bootstrap.CULTIVAR_INSTANCES,
		root=folder,
	)
	for entry in (item for item in listed.split("\0") if item):
		if not py_lib_py_module.is_artifact_path(entry.rstrip("/")):
			continue
		if not entry.endswith("/"):
			files.append(entry)
			continue
		for parent, _children, names in os.walk(folder / entry):
			files.extend((Path(parent) / name).relative_to(folder).as_posix() for name in names)
	return sorted(files)


def artifact_of(path: str) -> tuple[str, str]:
	# The `@Concept - Folder` holds the collector; the `@Artifact` is the
	# collector's child the file sits in.
	parts = path.split("/")
	at = parts.index(py_lib_py_module.ARTIFACTS_COLLECTOR, len(Path(py_bootstrap.CULTIVAR_INSTANCES).parts))
	return "/".join(parts[:at]), "/".join(parts[: at + 2])


# ---------------------------------------------------------------------------
# Removing a `@Work Grove`
# ---------------------------------------------------------------------------

def runs_inside(folder: Path, *, root: Path | None = None) -> bool:
	for here in (root or py_bootstrap.GROVE_FOLDER_ROOT, Path.cwd()):
		here = here.resolve()
		if here == folder or folder in here.parents:
			return True
	return False


def outside_links(folder: Path) -> list[dict]:
	# A removal that follows a link deletes what it points at, so a link to a
	# `@Folder` out of the `@Work Grove` holds the removal back. A link to a file has
	# nothing to follow: a venv on Unix links its python to that of the `@Operating System`.
	links: list[dict] = []
	stack = [folder]
	while stack:
		with os.scandir(stack.pop()) as entries:
			for entry in entries:
				if entry.is_symlink():
					target = Path(os.path.realpath(entry.path))
					if target.is_dir() and target != folder and folder not in target.parents:
						links.append({"path": Path(entry.path).relative_to(folder).as_posix(), "target": str(target)})
				elif entry.is_dir(follow_symlinks=False):
					stack.append(Path(entry.path))
	return sorted(links, key=lambda link: link["path"])


def files_under(folder: Path) -> list[str]:
	return sorted(
		(Path(parent) / name).relative_to(folder).as_posix()
		for parent, _children, names in os.walk(folder)
		for name in names
	)
