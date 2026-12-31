import sys
from pathlib import Path

import pycli_launcher

import artifact_history_py_module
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
		raise RuntimeError(f"{source} has no `@Staging Branch`, which the `@Work Grove` starts from")
	if folder.resolve() in registered:
		if registered[folder.resolve()].version_control_branch != work_grove_branch:
			raise RuntimeError(f"{folder} is a `@Work Grove` on another `@Version Control Branch` than {work_grove_branch}")
		if not folder.is_dir():
			raise RuntimeError(f"{folder} is registered and gone. Retire this `@Work Grove` before planting again.")
		held = version_control_branch_py_module.branch_commit(work_grove_branch, root=grove)
		common = version_control_py_module.common_commit(left=held, right=start, root=grove) if held else None
		if held is None or common is None:
			raise RuntimeError(f"Cannot find the starting commit of {work_grove_branch}")
		pycli_launcher.read_entry(folder, commit=held)
		return common, True
	if folder.exists():
		raise RuntimeError(f"{folder} is in the way and is not a `@Work Grove`")
	if version_control_branch_py_module.branch_commit(work_grove_branch, root=grove) is not None:
		raise RuntimeError(f"{work_grove_branch} already exists with no `@Work Grove`. Choose another name")
	# Once opened, the branch keeps this commit even after the source moves on.
	# Check it before planting a folder its install cannot run in.
	try:
		pycli_launcher.read_entry(source, commit=start)
	except RuntimeError as exc:
		origin = "HEAD" if trial else _STAGING_BRANCH
		raise RuntimeError(f"Cannot plant from {origin} in {source}. {exc}") from exc
	_step(f"{folder.name}: opening {work_grove_branch} at {start}")
	version_control_worktree_py_module.open_worktree(folder, name=work_grove_branch, commit=start, root=grove)
	return start, False


# ---------------------------------------------------------------------------
# Plant
# ---------------------------------------------------------------------------

def _dev_branch_ahead(grove: Path) -> int | None:
	staging = version_control_branch_py_module.branch_commit(_STAGING_BRANCH, root=grove)
	dev = version_control_branch_py_module.branch_commit(_DEV_BRANCH, root=grove)
	if staging is None or dev is None:
		return None
	return version_control_py_module.commit_count(since=staging, until=dev, root=grove)


def plant(name: str, *, trial: bool = False, root: Path | None = None) -> dict:
	work_grove_branch = work_grove_py_module.trial_work_grove_branch(name) if trial else work_grove_py_module.work_grove_branch(name)
	folder = work_grove_py_module.work_grove_folder(name, root=root)
	grove = py_lib_py_module.primary_grove_folder(root=root)
	# A `@Trial Work Grove` takes what the `@Folder` it is planted from holds. Any other
	# `@Work Grove` takes what the `@Staging Branch` holds, and what is
	# `@Grove Version Control Standard - Left Undone by a Merge` from the `@Grove`.
	source = version_control_worktree_py_module.worktree_root(root=root) if trial else grove
	if source is None:
		raise RuntimeError("Could not find the source folder")
	start, resumed = _add_worktree(
		grove=grove, folder=folder, work_grove_branch=work_grove_branch, source=source, trial=trial
	)

	try:
		_step(f"{name}: copying {_ENV_FILE} and each @Artifact")
		env = (source / _ENV_FILE).is_file()
		if env:
			py_lib_py_module.copy_missing(source / _ENV_FILE, target=folder / _ENV_FILE)
		artifacts = artifact_history_py_module.take_snapshot(folder, source=source, commit=start)
	except (RuntimeError, OSError) as exc:
		again = f"plant_a_work_grove_py_script {name}" + (" --trial" if trial else "")
		raise RuntimeError(
			f"{exc}\nThe `@Work Grove` at {folder} is half planted; {again} again finishes it."
		) from exc

	planted = {
		"ok": True,
		"status": "planted",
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
	}
	return install_what_arrived_py_module.install_in_updated_grove(planted, root=folder)


# ---------------------------------------------------------------------------
# Refresh
# ---------------------------------------------------------------------------

def refresh_artifacts(name: str, *, root: Path | None = None) -> dict:
	folder = version_control_worktree_py_module.worktree_root(root=root)
	if (
		folder is None or folder != work_grove_py_module.work_grove_folder(name, root=root)
		or version_control_branch_py_module.current_version_control_branch(root=folder) != work_grove_py_module.work_grove_branch(name)
	):
		raise RuntimeError(f"Refresh from inside the `@Work Grove` named {name}.")
	return artifact_history_py_module.refresh_snapshot(folder, source=py_lib_py_module.primary_grove_folder(root=folder))
