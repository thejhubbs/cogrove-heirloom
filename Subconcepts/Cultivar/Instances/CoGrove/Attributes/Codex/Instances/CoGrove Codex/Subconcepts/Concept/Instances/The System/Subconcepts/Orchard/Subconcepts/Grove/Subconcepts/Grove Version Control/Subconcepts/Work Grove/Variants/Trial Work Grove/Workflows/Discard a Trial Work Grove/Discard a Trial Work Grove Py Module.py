from pathlib import Path

import py_lib_py_module
import version_control_py_module
import work_grove_py_module


_HEADS = "refs/heads/"


class DiscardATrialWorkGroveError(RuntimeError):
	pass


def _commit_of(ref: str, *, root: Path) -> str | None:
	result = version_control_py_module.run_git_raw("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", root=root)
	return result.stdout.strip() if result.returncode == 0 else None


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


def _delete_trial_work_grove_branch(ref: str, *, grove: Path) -> str | None:
	# Read once its `@Work Grove` is gone, when no commit can still land on it.
	commit = _commit_of(ref, root=grove)
	if commit is None:
		return None
	deletion = version_control_py_module.run_git_raw("update-ref", "-d", ref, commit, root=grove)
	if deletion.returncode != 0:
		detail = (deletion.stderr or deletion.stdout or "").strip()
		raise DiscardATrialWorkGroveError(f"git update-ref failed in {grove}: {detail}")
	return commit


def discard(name: str, *, root: Path | None = None) -> dict:
	try:
		trial_work_grove_branch = work_grove_py_module.trial_work_grove_branch(name)
		folder = work_grove_py_module.work_grove_folder(name, root=root)
		grove = py_lib_py_module.primary_grove_folder(root=root)
		registered = version_control_py_module.registered_worktrees(root=grove)
	except (ValueError, RuntimeError) as exc:
		raise DiscardATrialWorkGroveError(str(exc)) from exc
	base = {"name": name, "trial_work_grove_branch": trial_work_grove_branch, "work_grove": str(folder), "primary_grove_folder": str(grove)}
	ref = _HEADS + trial_work_grove_branch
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
	if not is_registered and _commit_of(ref, root=grove) is None:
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
		removal = version_control_py_module.run_git_raw("worktree", "remove", "--force", str(folder), root=grove)
		if removal.returncode != 0 and folder in version_control_py_module.registered_worktrees(root=grove):
			detail = (removal.stderr or removal.stdout or "").strip()
			return _refused(
				base,
				status="remove_refused",
				reason=f"git refused to remove {folder}, and removed nothing: {detail}",
			)
	# A removal git could not finish unregisters the worktree and deletes
	# all it can, leaving what a process holds open.
	trial_work_grove_branch_deleted = _delete_trial_work_grove_branch(ref, grove=grove)
	if folder.exists():
		return _left_over(base, folder=folder, trial_work_grove_branch_deleted=trial_work_grove_branch_deleted)
	return {**base, "ok": True, "status": "discarded", "removed": is_registered, "trial_work_grove_branch_deleted": trial_work_grove_branch_deleted}
