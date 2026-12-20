import os
import shutil
import sys
import time
from pathlib import Path

import py_bootstrap

import install_what_arrived_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_worktree_py_module
import work_grove_py_module


_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_ENV_FILE = ".env"
_PARTIAL_SUFFIX = ".planting"


class PlantAWorkGroveError(RuntimeError):
	pass


def _step(message: str) -> None:
	print(message, file=sys.stderr)


# ---------------------------------------------------------------------------
# The worktree
# ---------------------------------------------------------------------------

def _add_worktree(*, grove: Path, folder: Path, work_grove_branch: str, source: Path, trial: bool) -> tuple[str, bool]:
	registered = version_control_worktree_py_module.registered_worktrees(root=grove)
	start = (
		version_control_py_module.current_commit(root=source) if trial
		else version_control_branch_py_module.branch_commit(_STAGING_BRANCH, root=grove)
	)
	if start is None:
		raise PlantAWorkGroveError(f"{source} has no `@Staging Branch`, which the `@Work Grove` starts from")
	if folder.resolve() in registered:
		if registered[folder.resolve()].version_control_branch != work_grove_branch:
			raise PlantAWorkGroveError(f"{folder} is a `@Work Grove` on another `@Version Control Branch` than {work_grove_branch}")
		if not folder.is_dir():
			raise PlantAWorkGroveError(f"{folder} is registered and gone. Retire this `@Work Grove` before planting again.")
		held = version_control_branch_py_module.branch_commit(work_grove_branch, root=grove)
		common = version_control_py_module.common_commit(left=held, right=start, root=grove) if held else None
		if common is None:
			raise PlantAWorkGroveError(f"Cannot find the starting commit of {work_grove_branch}")
		return common, True
	if folder.exists():
		raise PlantAWorkGroveError(f"{folder} is in the way and is not a `@Work Grove`")
	if version_control_branch_py_module.branch_commit(work_grove_branch, root=grove) is not None:
		raise PlantAWorkGroveError(f"{work_grove_branch} already exists with no `@Work Grove`. Choose another name")
	_step(f"{folder.name}: opening {work_grove_branch} at {start}")
	version_control_worktree_py_module.open_worktree(folder, name=work_grove_branch, commit=start, root=grove)
	return start, False


# ---------------------------------------------------------------------------
# Copying what is `@Grove Version Control Standard - Left Undone by a Merge`
# ---------------------------------------------------------------------------

def _copy_missing(*, source: Path, target: Path) -> bool:
	# Planting fills what the `@Work Grove` lacks and never overwrites, so a rerun
	# keeps each edit made there. The copy lands whole or not at all.
	if target.exists():
		return False
	target.parent.mkdir(parents=True, exist_ok=True)
	partial = target.with_name(target.name + _PARTIAL_SUFFIX)
	shutil.copy2(source, partial)
	os.replace(partial, target)
	return True


def _copy_artifacts(*, source: Path, folder: Path, commit: str) -> dict:
	held = set(version_control_py_module.folders_under(py_bootstrap.CULTIVAR_INSTANCES, commit=commit, root=source))
	copied: set[str] = set()
	left_behind: set[str] = set()
	files = 0
	for path in work_grove_py_module.artifact_files(source):
		concept, artifact = work_grove_py_module.artifact_of(path)
		if concept not in held:
			left_behind.add(artifact)
			continue
		copied.add(artifact)
		if _copy_missing(source=source / path, target=folder / path):
			files += 1
	return {"copied": len(copied), "files": files, "left_behind": sorted(left_behind)}


# ---------------------------------------------------------------------------
# Installs
# ---------------------------------------------------------------------------

def _check_summary(report: dict) -> dict:
	return {
		"ok": report.get("ok"),
		"not_ok": [item for item in report.get("checks", []) if item.get("status") != "ok"],
	}


def _dev_branch_ahead(grove: Path) -> int | None:
	staging = version_control_branch_py_module.branch_commit(_STAGING_BRANCH, root=grove)
	dev = version_control_branch_py_module.branch_commit(_DEV_BRANCH, root=grove)
	if staging is None or dev is None:
		return None
	return version_control_py_module.commit_count(since=staging, until=dev, root=grove)


# ---------------------------------------------------------------------------
# Plant
# ---------------------------------------------------------------------------

def plant(name: str, *, trial: bool = False, root: Path | None = None) -> dict:
	began = time.monotonic()
	try:
		work_grove_branch = work_grove_py_module.trial_work_grove_branch(name) if trial else work_grove_py_module.work_grove_branch(name)
		folder = work_grove_py_module.work_grove_folder(name, root=root)
	except ValueError as exc:
		raise PlantAWorkGroveError(str(exc)) from exc
	grove = py_lib_py_module.primary_grove_folder(root=root)
	# A `@Trial Work Grove` takes what the `@Folder` it is planted from holds. Any other
	# `@Work Grove` takes what the `@Staging Branch` holds, and what is
	# `@Grove Version Control Standard - Left Undone by a Merge` from the `@Grove`.
	source = version_control_worktree_py_module.worktree_root(root=root) if trial else grove
	if source is None:
		raise PlantAWorkGroveError("Could not find the source folder")
	try:
		start, resumed = _add_worktree(
			grove=grove, folder=folder, work_grove_branch=work_grove_branch, source=source, trial=trial
		)
	except RuntimeError as exc:
		raise PlantAWorkGroveError(str(exc)) from exc

	try:
		_step(f"{name}: copying {_ENV_FILE} and each @Artifact")
		env = (source / _ENV_FILE).is_file()
		if env:
			_copy_missing(source=source / _ENV_FILE, target=folder / _ENV_FILE)
		artifacts = _copy_artifacts(source=source, folder=folder, commit=start)
		arrived = install_what_arrived_py_module.install_what_arrived(root=folder)
		if not arrived["ok"]:
			raise RuntimeError(arrived["reason"])
	# RuntimeError covers `@Plant a Work Grove Py Module Wrapper - PlantAWorkGroveError`,
	# `@Create a Grove Py Module Wrapper - CreateAGroveError`, and a failed listing.
	except (RuntimeError, OSError) as exc:
		again = f"plant_a_work_grove_py_script {name}" + (" --trial" if trial else "")
		raise PlantAWorkGroveError(
			f"{exc}\nThe `@Work Grove` at {folder} is half planted; {again} again finishes it."
		) from exc

	return {
		"name": name,
		"work_grove_branch": work_grove_branch,
		"work_grove": str(folder),
		"primary_grove_folder": str(grove),
		"source": str(source),
		"started_from": start,
		"resumed": resumed,
		"dev_branch_ahead_of_staging_branch": _dev_branch_ahead(grove),
		"env": env,
		"artifacts": artifacts,
		"install_dependencies": arrived["install_dependencies"],
		"check_a_grove": _check_summary(arrived["check"]),
		"seconds": round(time.monotonic() - began),
	}
