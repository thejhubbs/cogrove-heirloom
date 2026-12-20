import importlib
import time
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import bring_staging_in_py_module
from concept_py_module import Concept
import create_a_grove_py_module
import grove_version_control_py_module
import heading_hook_py_module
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
_SWEEP_MESSAGE = "`@Start a Session`: each `@Artifact` as the `@AI Session` found it"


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


def _raisers_of_problems() -> list[str]:
	return [section["concept"] for section in heading_hook_py_module.collect(_RAISES_PROBLEMS)]


def _problems_of(concept: str) -> list[str]:
	# A reading that breaks must not stop the `@AI Session`, nor hide what the others raise.
	try:
		py_module = importlib.import_module(py_lib_py_module.identifier_from_concept(concept) + "_py_module")
		return py_module.problems()
	except Exception as exc:
		return [f"`@{concept}` failed: {_said(exc)}"]


def collect_problems() -> list[str]:
	try:
		concepts = _raisers_of_problems()
	except Exception as exc:
		return [f"Finding each `@Concept` that raises problems failed: {_said(exc)}"]
	return [problem for concept in concepts for problem in _problems_of(concept)]


def _raised_problems() -> list[str]:
	# This process loaded its code before the update. A new one reads the code that arrived.
	try:
		return create_a_grove_py_module.run_py_script(
			_PY_SCRIPT, root=py_bootstrap.GROVE_FOLDER_ROOT, args=(_PROBLEMS_FLAG,)
		)["problems"]
	except Exception as exc:
		return [f"Collecting the problems each `@Concept` raises failed: {_said(exc)}"]


def _tend_folder(payload: dict, *, warnings: list[str]) -> None:
	try:
		if py_lib_py_module.is_work_grove():
			return
		_sweep_artifact_history(warnings=warnings)
		if version_control_branch_py_module.current_version_control_branch() != grove_version_control_py_module.DEV_BRANCH:
			return
	except Exception as exc:
		warnings.append(f"Reading which folder this is failed: {_said(exc)}")
		return
	payload["bring_staging_in"] = _bring_staging_in()
	try:
		payload["version"] = grove_version_control_py_module.current_version()
	except Exception as exc:
		warnings.append(f"Reading the version of this `@Grove` failed: {_said(exc)}")


def _said(exc: Exception) -> str:
	return str(exc) or type(exc).__name__


def _sweep_artifact_history(*, warnings: list[str]) -> None:
	# Before any work of the session, so a bad edit made in it can be undone
	# to the state the session started from.
	try:
		artifact_history_py_module.sweep(message=_SWEEP_MESSAGE)
	except Exception as exc:
		warnings.append(f"`@Artifact History` was not swept: {_said(exc)}")


def _bring_staging_in() -> dict:
	try:
		result = bring_staging_in_py_module.bring_staging_in()
		given_up_at = time.monotonic() + _TURN_WAIT_SECONDS
		while result["status"] == "busy" and time.monotonic() < given_up_at:
			time.sleep(_TURN_POLL_SECONDS)
			result = bring_staging_in_py_module.bring_staging_in()
	except Exception as exc:
		return {"ok": False, "status": "failed", "reason": f"The `@Staging Branch` was not brought in: {_said(exc)}"}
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
		warnings.append(f"Reading each `@Tended Codebase` failed: {_said(exc)}")
	warnings.extend(_raised_problems())
	# A broken install must still leave the caller the result of the merge.
	try:
		skill = Concept.parse("Start a Session", facet="Skill").to_file_path()
		report["files"] = {skill.stem: skill.read_text(encoding="utf-8")}
	except (OSError, ValueError, RuntimeError) as exc:
		warnings.append(f"Reading `@Start a Session Skill` failed: {_said(exc)}")
	return {"warnings": warnings, **report} if warnings else report
