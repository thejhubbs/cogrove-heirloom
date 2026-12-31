from pathlib import Path

import py_lib_py_module
import version_control_branch_py_module
import version_control_worktree_py_module
import work_grove_py_module


def _delete_trial_work_grove_branch(name: str, *, grove: Path) -> str | None:
	# Read once its `@Work Grove` is gone, when no commit can still land on it.
	commit = version_control_branch_py_module.branch_commit(name, root=grove)
	if commit is None:
		return None
	version_control_branch_py_module.delete_branch(name, expected=commit, root=grove)
	return commit


def discard(name: str, *, root: Path | None = None) -> dict:
	trial_work_grove_branch = work_grove_py_module.trial_work_grove_branch(name)
	folder = work_grove_py_module.work_grove_folder(name, root=root)
	grove = py_lib_py_module.primary_grove_folder(root=root)
	registered = version_control_worktree_py_module.registered_worktrees(root=grove)
	base = {"name": name, "trial_work_grove_branch": trial_work_grove_branch, "work_grove": str(folder), "primary_grove_folder": str(grove)}
	inside = work_grove_py_module.inside(base, py_script="discard_a_trial_work_grove_py_script", root=root)
	if inside is not None:
		return inside

	is_registered = folder in registered
	if is_registered and registered[folder].version_control_branch != trial_work_grove_branch:
		raise RuntimeError(
			f"{folder} is a `@Work Grove` on {registered[folder].version_control_branch or 'no `@Version Control Branch`'}, which is no trial; it is left alone"
		)
	if not is_registered and version_control_branch_py_module.branch_commit(trial_work_grove_branch, root=grove) is None:
		if folder.exists():
			return work_grove_py_module.left_over(base, trial_work_grove_branch_deleted=None)
		raise RuntimeError(
			f"there is no `@Trial Work Grove` named {name}: no folder at {folder} and no {trial_work_grove_branch}"
		)

	if is_registered:
		try:
			version_control_worktree_py_module.remove_worktree(folder, name=trial_work_grove_branch, discard=True, root=grove)
		except RuntimeError as exc:
			return py_lib_py_module.refused(base, status="remove_refused", reason=f"Could not remove {folder}. {exc}")
	trial_work_grove_branch_deleted = _delete_trial_work_grove_branch(trial_work_grove_branch, grove=grove)
	if folder.exists():
		return work_grove_py_module.left_over(base, trial_work_grove_branch_deleted=trial_work_grove_branch_deleted)
	return {**base, "ok": True, "status": "discarded", "removed": is_registered, "trial_work_grove_branch_deleted": trial_work_grove_branch_deleted}
