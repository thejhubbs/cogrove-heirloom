from pathlib import Path

import py_lib_py_module
import version_control_branch_py_module
import version_control_worktree_py_module
import work_grove_py_module


class DiscardATrialWorkGroveError(RuntimeError):
	pass


def _refused(base: dict, *, status: str, reason: str, **extra) -> dict:
	return {**base, **extra, "ok": False, "status": status, "reason": reason}


def _left_over(base: dict, *, folder: Path, trial_work_grove_branch_deleted: str | None) -> dict:
	return _refused(
		base,
		status="leftover",
		reason=(
			f"{folder} is no `@Work Grove` of the `@Grove - Primary` now, and still holds files a process kept open. "
			"Close each editor tab, terminal or program using a file or folder in it, then delete the folder."
		),
		leftover=work_grove_py_module.files_under(folder),
		trial_work_grove_branch_deleted=trial_work_grove_branch_deleted,
	)


def _delete_trial_work_grove_branch(name: str, *, grove: Path) -> str | None:
	# Read once its `@Work Grove` is gone, when no commit can still land on it.
	commit = version_control_branch_py_module.branch_commit(name, root=grove)
	if commit is None:
		return None
	try:
		version_control_branch_py_module.delete_branch(name, expected=commit, root=grove)
	except RuntimeError as exc:
		raise DiscardATrialWorkGroveError(str(exc)) from exc
	return commit


def discard(name: str, *, root: Path | None = None) -> dict:
	try:
		trial_work_grove_branch = work_grove_py_module.trial_work_grove_branch(name)
		folder = work_grove_py_module.work_grove_folder(name, root=root)
		grove = py_lib_py_module.primary_grove_folder(root=root)
		registered = version_control_worktree_py_module.registered_worktrees(root=grove)
	except (ValueError, RuntimeError) as exc:
		raise DiscardATrialWorkGroveError(str(exc)) from exc
	base = {"name": name, "trial_work_grove_branch": trial_work_grove_branch, "work_grove": str(folder), "primary_grove_folder": str(grove)}
	if work_grove_py_module.runs_inside(folder, root=root):
		return _refused(
			base,
			status="inside",
			reason=(
				f"This run is inside {folder}, and a removal would leave its shell in a folder that is gone. Run "
				f"`pycli -C \"{grove}\" discard_a_trial_work_grove_py_script {name}` from a shell whose folder is outside it."
			),
		)

	is_registered = folder in registered
	if is_registered and registered[folder].version_control_branch != trial_work_grove_branch:
		raise DiscardATrialWorkGroveError(
			f"{folder} is a `@Work Grove` on {registered[folder].version_control_branch or 'no `@Version Control Branch`'}, which is no trial; it is left alone"
		)
	if not is_registered and version_control_branch_py_module.branch_commit(trial_work_grove_branch, root=grove) is None:
		if folder.exists():
			return _left_over(base, folder=folder, trial_work_grove_branch_deleted=None)
		raise DiscardATrialWorkGroveError(
			f"there is no `@Trial Work Grove` named {name}: no folder at {folder} and no {trial_work_grove_branch}"
		)

	if is_registered:
		links = work_grove_py_module.outside_links(folder) if folder.is_dir() else []
		if links:
			return _refused(
				base,
				status="linked",
				reason=f"{folder} holds a link to a folder outside it, which a removal could delete through. Remove each link first.",
				links=links,
			)
		try:
			version_control_worktree_py_module.remove_worktree(folder, name=trial_work_grove_branch, discard=True, root=grove)
		except RuntimeError as exc:
			return _refused(base, status="remove_refused", reason=f"Could not remove {folder}. {exc}")
	trial_work_grove_branch_deleted = _delete_trial_work_grove_branch(trial_work_grove_branch, grove=grove)
	if folder.exists():
		return _left_over(base, folder=folder, trial_work_grove_branch_deleted=trial_work_grove_branch_deleted)
	return {**base, "ok": True, "status": "discarded", "removed": is_registered, "trial_work_grove_branch_deleted": trial_work_grove_branch_deleted}
