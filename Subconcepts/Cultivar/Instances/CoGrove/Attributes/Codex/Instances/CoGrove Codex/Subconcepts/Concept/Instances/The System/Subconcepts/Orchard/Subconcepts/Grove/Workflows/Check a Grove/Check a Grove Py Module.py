import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path

import py_bootstrap

import dependency_py_module
import heading_hook_py_module
import orchard_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_repository_py_module
import version_control_worktree_py_module


# No third-party imports. This runs on a `@Grove` with nothing installed.

_OK = "ok"
_WARN = "warn"
_FAIL = "fail"

_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_SYSTEM = version_control_py_module.SYSTEM_NAME
_VERSION_CONTROL_BRANCH_USES = {
	_MAIN_BRANCH: "`@Main Branch`, which `@Make a Release` moves",
	_STAGING_BRANCH: "`@Staging Branch`, which every folder starts from, brings in and lands on",
}
_CHECKS_ITS_REQUIREMENTS = "`@Check a Grove - Provides a Heading Hook - Checks Its Requirements`"
_CHECK_HEADING = re.compile(r"### (\S(?:.*\S)?) \((warn|fail) on error\)")


def _result(name: str, *, status: str, detail: str) -> dict:
	return {"name": name, "status": status, "detail": detail}


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _check_repository(root: Path) -> dict:
	try:
		top = version_control_worktree_py_module.worktree_root(root=root)
	except RuntimeError as exc:
		return _result(_SYSTEM, status=_FAIL, detail=" ".join(str(exc).split()))
	if top != root.resolve():
		return _result(
			_SYSTEM,
			status=_FAIL,
			detail="No `@Version Control Repository` here. A `@Grove` is planted by `@Create a Grove` or cloned from its remote, "
			"and brings its history",
		)
	if not version_control_repository_py_module.has_commits(root=root):
		return _result(
			_SYSTEM, status=_FAIL,
			detail="no commit yet. A planted or cloned `@Grove` has a commit from its start",
		)
	head = version_control_py_module.current_commit(root=root)
	version_control_branch = version_control_branch_py_module.current_version_control_branch(root=root)
	where = f" on {version_control_branch}" if version_control_branch else " on no `@Version Control Branch`"
	# Each kind of `@Grove` is held to each `@Version Control Branch` it needs. A `@Work Grove` is
	# on the `@Work Grove - Branch` and needs the `@Staging Branch`, which it starts from and
	# lands on. An `@Heirloom` left as cloned follows the `@Heirloom - Channel` and needs no
	# other `@Version Control Branch`. Each other `@Grove` is checked for the branches it needs for work.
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
		return _result(_SYSTEM, status=_WARN, detail="; ".join(warnings))
	return _result(_SYSTEM, status=_OK, detail=f"Commit {head[:12]}{where}")


def _lacking(root: Path, *, needed: tuple[str, ...]) -> list[str]:
	warnings = []
	for name in needed:
		if version_control_branch_py_module.branch_commit(name, root=root) is not None:
			continue
		start = _MAIN_BRANCH if name == _STAGING_BRANCH else _STAGING_BRANCH
		if name == _MAIN_BRANCH and version_control_branch_py_module.branch_commit(start, root=root) is None:
			start = None
		makes = version_control_branch_py_module.missing_branch_instruction(name, start=start, root=root)
		warnings.append(f"no {_VERSION_CONTROL_BRANCH_USES[name]} ({makes})")
	return warnings


def _check_commit_identity(root: Path) -> dict:
	ready, detail = version_control_repository_py_module.commit_identity(root=root)
	return _result(f"{_SYSTEM} identity", status=_OK if ready else _FAIL, detail=detail)


def _contribution(section: dict, *, root: Path, environ: Mapping[str, str], on_error: str) -> tuple[str, str]:
	concept = section["concept"]
	module = heading_hook_py_module.consumer_module(section)
	answer = module.check_grove(root=root, environ=environ)
	if not isinstance(answer, tuple) or len(answer) != 2:
		raise ValueError(f"{concept}.check_grove must return (status, detail)")
	status, detail = answer
	if not isinstance(status, str) or status not in (_OK, _WARN, on_error) or not isinstance(detail, str):
		raise ValueError(f"{concept}.check_grove returned an invalid status or detail")
	return status, detail


def _requirement(section: dict, *, root: Path, environ: Mapping[str, str], names: set[str]) -> dict:
	heading = section["answer"].partition("\n")[0]
	match = _CHECK_HEADING.fullmatch(heading)
	if not match or match[1] in names:
		names.add(f"{section['concept']} requirements")
		if match:
			raise ValueError(f"Duplicate check name {match[1]!r}")
		raise ValueError("Expected ### <check name> (warn on error) or ### <check name> (fail on error)")
	name, on_error = match.groups()
	names.add(name)
	try:
		status, detail = _contribution(section, root=root, environ=environ, on_error=on_error)
	except Exception as exc:
		status, detail = on_error, f"{type(exc).__name__}: {exc}"
	return _result(name, status=status, detail=detail)


def _reported(response: heading_hook_py_module.Response) -> dict:
	if response.section is None:
		return _result(
			"requirement checks", status=_FAIL,
			detail=f"Could not collect {response.reference}. Check `@Version Control` and the hook, then rerun. {response.error}",
		)
	if response.value is None:
		return _result(f"{response.section['concept']} requirements", status=_FAIL, detail=response.error)
	return response.value


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _guard(*, name: str, run: Callable[[], dict]) -> dict:
	try:
		return run()
	except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
		return _result(name, status=_FAIL, detail=f"{type(exc).__name__}: {exc}")


def check(
	*,
	environ: Mapping[str, str] | None = None,
) -> dict:
	# The `@Grove` it runs in, and no other: the interpreter, the launcher,
	# and the harness it reads all belong to this one.
	root = py_bootstrap.GROVE_FOLDER_ROOT
	env: Mapping[str, str] = os.environ if environ is None else environ
	names: set[str] = set()

	def built_in_checks(_):
		checks = [
			_guard(name=_SYSTEM, run=lambda: _check_repository(root)),
			_guard(name=f"{_SYSTEM} identity", run=lambda: _check_commit_identity(root)),
		]
		dependency_py_module.manage(dependency_py_module.Inspection(root=root, environ=env, checks=checks))
		names.update(item["name"] for item in checks)
		return checks

	with heading_hook_py_module.one_scan():
		report = heading_hook_py_module.run(
			operation=built_in_checks,
			after=[heading_hook_py_module.Hook(
				reference=_CHECKS_ITS_REQUIREMENTS,
				respond=lambda section, _: _requirement(section, root=root, environ=env, names=names),
				on_error="fail",
				problem=lambda check: check["detail"] if check["status"] == _FAIL else None,
			)],
		)
	if report.error is not None:
		raise RuntimeError(report.error)
	return {
		"ok": report.ok and all(item["status"] != _FAIL for item in report.result),
		"root": str(root),
		"checks": [*report.result, *map(_reported, report.after)],
	}
