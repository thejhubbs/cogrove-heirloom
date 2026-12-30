from pathlib import Path

import grove_version_control_py_module
import orchard_py_module
import py_lib_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_repository_py_module
import version_control_worktree_py_module


_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_USES = {
	_MAIN_BRANCH: "`@Main Branch`, which `@Make a Release` moves",
	_STAGING_BRANCH: "`@Staging Branch`, which every folder starts from, brings in and lands on",
}


def check_repository(root: Path) -> tuple[str, str]:
	try:
		top = version_control_worktree_py_module.worktree_root(root=root)
	except RuntimeError as exc:
		return "fail", " ".join(str(exc).split())
	if top != root.resolve():
		return "fail", (
			"No `@Version Control Repository` here. A `@Grove` is planted by `@Create a Grove` or cloned from its remote, "
			"and brings its history"
		)
	if not version_control_repository_py_module.has_commits(root=root):
		return "fail", "no commit yet. A planted or cloned `@Grove` has a commit from its start"
	head = version_control_py_module.current_commit(root=root)
	version_control_branch = version_control_branch_py_module.current_version_control_branch(root=root)
	where = f" on {version_control_branch}" if version_control_branch else " on no `@Version Control Branch`"
	if py_lib_py_module.is_work_grove(root=root):
		warnings = _lacking(root, needed=(_STAGING_BRANCH,))
	elif orchard_py_module.orchard_place(root=root)[0] == orchard_py_module.HEIRLOOM_GROVE:
		warnings = []
		if version_control_branch not in orchard_py_module.HEIRLOOM_CHANNELS:
			warnings.append(
				f"`@Heirloom` is{where}, not on the `@Main Branch` or the `@Staging Branch`, the two an "
				f"`@Heirloom - Channel` can be; work is made in a `@Grove` of your own ({version_control_branch_py_module.open_branch_instruction(_MAIN_BRANCH)} "
				f"for each `@Release` or {version_control_branch_py_module.open_branch_instruction(_STAGING_BRANCH)} for each `@Landing`, by `@The User`, once "
				"nothing made here is left to carry out)"
			)
	else:
		warnings = _lacking(root, needed=(_MAIN_BRANCH, _STAGING_BRANCH))
		if version_control_branch != _DEV_BRANCH:
			start = None if version_control_branch_py_module.branch_commit(_DEV_BRANCH, root=root) else _STAGING_BRANCH
			enter = version_control_branch_py_module.open_branch_instruction(_DEV_BRANCH, start=start)
			warnings.append(
				f"`@Grove` is{where}, not on the `@Dev Branch`, where Direct work is made ({enter})"
			)
	if warnings:
		return "warn", "; ".join(warnings)
	return "ok", f"Commit {head[:12]}{where}"


def _lacking(root: Path, *, needed: tuple[str, ...]) -> list[str]:
	warnings = []
	for name in needed:
		if version_control_branch_py_module.branch_commit(name, root=root) is not None:
			continue
		start = _MAIN_BRANCH if name == _STAGING_BRANCH else _STAGING_BRANCH
		if name == _MAIN_BRANCH and version_control_branch_py_module.branch_commit(start, root=root) is None:
			start = None
		makes = version_control_branch_py_module.missing_branch_instruction(name, start=start, root=root)
		warnings.append(f"no {_USES[name]} ({makes})")
	return warnings
