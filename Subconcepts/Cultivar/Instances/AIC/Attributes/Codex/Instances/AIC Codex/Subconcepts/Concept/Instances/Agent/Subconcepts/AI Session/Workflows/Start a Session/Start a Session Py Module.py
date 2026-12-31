import time
from pathlib import Path

import py_bootstrap

import bring_staging_in_py_module
import grove_version_control_py_module
import heading_hook_py_module
import py_cli_py_module
import py_lib_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_worktree_py_module


_PY_SCRIPT = "start_a_session_py_script"
_PROBLEMS_FLAG = "--problems"
_TENDED_CODEBASES_RELATIVE = "Tended Codebases"
_RAISES_PROBLEMS = "`@Start a Session - Provides a Heading Hook - Raises Problems`"
# A second live opening may have to wait for a fetch and install in the same folder.
_TURN_WAIT_SECONDS = 20.0
_TURN_POLL_SECONDS = 0.25


def _tended_codebases_root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT / _TENDED_CODEBASES_RELATIVE


def _tended_codebases(root: Path, *, warnings: list[str]) -> list[dict]:
	if not root.is_dir():
		return []
	codebases: list[dict] = []
	for folder in sorted(p for p in root.iterdir() if p.is_dir()):
		label = f"{_TENDED_CODEBASES_RELATIVE}/{folder.name}"
		# A folder inside the `@Grove` must have its own history.
		try:
			if version_control_worktree_py_module.worktree_root(root=folder) != folder.resolve():
				warnings.append(f"{label} is not a {version_control_py_module.SYSTEM_NAME} repository")
				continue
			version_control_branch = version_control_branch_py_module.current_version_control_branch(root=folder)
			dirty = bool(version_control_py_module.uncommitted_paths(root=folder))
		except RuntimeError as exc:
			warnings.append(f"{label}: `@Version Control` failed. {exc}")
			continue
		codebases.append({
			"name": folder.name,
			"version_control_branch": version_control_branch,
			"dirty": dirty,
		})
	return codebases


def _lines_problem(lines: object) -> str | None:
	if isinstance(lines, list) and all(isinstance(line, str) for line in lines):
		return None
	return "problems() must return a list of strings"


def _warning(response: heading_hook_py_module.Response) -> str:
	if response.section is None:
		return f"Could not collect {response.reference}. {response.error}"
	return f"`@{response.section['concept']}` failed: {response.error}"


def _collect_problems() -> list[str]:
	responses = heading_hook_py_module.ask(
		_RAISES_PROBLEMS,
		respond=lambda section: heading_hook_py_module.consumer_module(section).problems(),
		problem=_lines_problem,
	)
	return [line for response in responses for line in ([_warning(response)] if response.error else response.value)]


def read_after_update() -> dict:
	# The warnings and instructions belong to the same call, after the update.
	problems = _collect_problems()
	report: dict = {"problems": problems}
	try:
		files = py_lib_py_module.CommittedFiles()
		skill = files.named("Start a Session Skill.mdai")
		report["files"] = {skill.stem: files.read_text(skill)}
	except (OSError, ValueError, RuntimeError) as exc:
		problems.append(f"Reading `@Start a Session Skill` failed: {py_lib_py_module.said(exc)}")
	return report


def _raised_problems() -> dict:
	try:
		report = py_cli_py_module.run_py_script(
			_PY_SCRIPT, root=py_bootstrap.GROVE_FOLDER_ROOT, args=(_PROBLEMS_FLAG,)
		)
		if not isinstance(report.get("problems"), list):
			raise ValueError("missing problems")
		return report
	except Exception as exc:
		return _without_new_process(exc)


def _without_new_process(exc: Exception) -> dict:
	# A broken install can keep the new process from starting. The skill
	# explaining how to settle it is still available through `@Version Control`.
	problems = [f"Collecting the problems each `@Concept` raises failed: {py_lib_py_module.said(exc)}"]
	try:
		commit = version_control_py_module.current_commit()
		paths = version_control_py_module.tracked_paths(commit=commit)
		path, = (p for p in paths if Path(p).name == "Start a Session Skill.mdai")
		text = version_control_py_module.text_at(path, commit=commit)
		if text is None:
			raise FileNotFoundError(path)
		return {"problems": problems, "files": {Path(path).stem: text}}
	except (OSError, ValueError, RuntimeError) as failed:
		problems.append(f"Reading `@Start a Session Skill` failed: {py_lib_py_module.said(failed)}")
		return {"problems": problems}


def _tend_folder(payload: dict, *, warnings: list[str]) -> None:
	try:
		if py_lib_py_module.is_work_grove():
			return
		if version_control_branch_py_module.current_version_control_branch() != grove_version_control_py_module.DEV_BRANCH:
			return
	except Exception as exc:
		warnings.append(f"Reading which folder this is failed: {py_lib_py_module.said(exc)}")
		return
	payload["bring_staging_in"] = _bring_staging_in()
	try:
		payload["version"] = grove_version_control_py_module.current_version()
	except Exception as exc:
		warnings.append(f"Reading the version of this `@Grove` failed: {py_lib_py_module.said(exc)}")


def _bring_staging_in() -> dict:
	try:
		result = bring_staging_in_py_module.bring_staging_in()
		given_up_at = time.monotonic() + _TURN_WAIT_SECONDS
		while result["status"] == "busy" and time.monotonic() < given_up_at:
			time.sleep(_TURN_POLL_SECONDS)
			result = bring_staging_in_py_module.bring_staging_in()
	except Exception as exc:
		return {"ok": False, "status": "failed", "reason": f"The `@Staging Branch` was not brought in: {py_lib_py_module.said(exc)}"}
	return result


def start_a_session() -> dict:
	report: dict = {}
	warnings: list[str] = []
	_tend_folder(report, warnings=warnings)
	try:
		codebases = _tended_codebases(_tended_codebases_root(), warnings=warnings)
		if codebases:
			report["tended_codebases"] = codebases
	except OSError as exc:
		warnings.append(f"Reading each `@Tended Codebase` failed: {py_lib_py_module.said(exc)}")
	updated = _raised_problems()
	warnings.extend(updated["problems"])
	if "files" in updated:
		report["files"] = updated["files"]
	return {"warnings": warnings, **report} if warnings else report
