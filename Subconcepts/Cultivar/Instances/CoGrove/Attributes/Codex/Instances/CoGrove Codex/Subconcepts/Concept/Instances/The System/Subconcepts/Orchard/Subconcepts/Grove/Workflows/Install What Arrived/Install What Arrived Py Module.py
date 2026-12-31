import json
from pathlib import Path

import py_bootstrap

import dependency_py_module
import grove_version_control_py_module
import heading_hook_py_module
import py_cli_py_module
import py_lib_py_module
import stub_artifacts_py_module
import version_control_py_module


# The state a step ends in. A step that failed, or that was held back, is left
# for whoever reads the report.
DONE = "done"
NOT_NEEDED = "not_needed"
FAILED = "failed"
HELD = "held"
_LEFT = (FAILED, HELD)

_RUNS_WHEN_WORK_ARRIVES = "`@Install What Arrived - Provides a Heading Hook - Runs When Work Arrives`"
_PY_SCRIPT = "install_what_arrived_py_script"
_CONCEPTS_FLAG = "--concepts"
_INSTALL = "install_dependencies_py_script"
_CHECK_FLAG = "--check"
# Names the commit this folder last ran on. Empty where nothing has run yet.
_INSTALLED_COMMIT = ".cache/installed-commit"
# How long a reason runs before it is cut. What a failed `@Command - Run` says
# usually ends with its cause, so a cut keeps more of the end than the start.
_REASON = 400
_REASON_START = _REASON // 3
# What the result of an update or a planting takes over from the installer's report.
_TAKEN_OVER = ("steps", "findings", "artifacts_wanted", "artifacts_error")


def step(name: str, *, command_line: str, state: str, reason: str | None = None, **extra: object) -> dict:
	taken: dict = {"step": name, "state": state, "command_line": command_line}
	if reason is not None:
		taken["reason"] = _in_one_line(reason)
	return {**taken, **extra}


def _in_one_line(reason: str) -> str:
	words = " ".join(reason.split())
	if len(words) <= _REASON:
		return words
	return f"{words[:_REASON_START]} ... {words[_REASON_START - _REASON:]}"


# ---------------------------------------------------------------------------
# Each Participating `@Concept`
# ---------------------------------------------------------------------------

def _step_problem(steps: object) -> str | None:
	if not isinstance(steps, list):
		return "install() must return a list of steps"
	for taken in steps:
		if not isinstance(taken, dict) or not isinstance(taken.get("step"), str) or not isinstance(taken.get("command_line"), str):
			return "install() must give each step a name and command_line"
		if taken.get("state") not in (DONE, NOT_NEEDED, FAILED, HELD):
			return f"install() gave {taken['step']!r} an invalid state"
		if taken["state"] in _LEFT and not isinstance(taken.get("reason"), str):
			return f"install() must give a reason for {taken['step']!r}"
	# An extra field that cannot cross the process boundary would lose every other report.
	try:
		json.dumps(steps)
	except (TypeError, ValueError) as exc:
		return f"install() returned steps that cannot be written as JSON. {exc}"
	return None


def _failed(response: heading_hook_py_module.Response) -> dict:
	name = response.section["concept"] if response.section is not None else response.reference
	return step(name, command_line=f"pycli {_PY_SCRIPT} {_CONCEPTS_FLAG}", state=FAILED, reason=response.error)


def install_concepts() -> list[dict]:
	responses = heading_hook_py_module.ask(
		_RUNS_WHEN_WORK_ARRIVES,
		respond=lambda section: heading_hook_py_module.consumer_module(section).install(),
		problem=_step_problem,
	)
	return [taken for response in responses for taken in ([_failed(response)] if response.error else response.value)]


# ---------------------------------------------------------------------------
# The whole of it
# ---------------------------------------------------------------------------

def _artifacts_wanted(root: Path) -> dict:
	# Read from the templates that arrived. A template the reader turns back
	# is the gate's to report, and the rest of the report stands.
	try:
		named = stub_artifacts_py_module.named_artifacts(root=root)
	except Exception as exc:  # noqa: BLE001 - reported
		return {"artifacts_wanted": [], "artifacts_error": f"{type(exc).__name__}: {exc}"}
	return {"artifacts_wanted": [rel for rel in named if not (root / rel).is_file()]}


def _concepts(root: Path) -> list[dict]:
	report, taken = _run("concepts", py_script=_PY_SCRIPT, root=root, args=(_CONCEPTS_FLAG,))
	if report is None:
		return [taken]
	steps = report.get("steps")
	if _step_problem(steps) or report.get("ok") is not verdict(steps)["ok"]:
		taken.update(state=FAILED, reason="the installer returned an incomplete list of steps")
		return [taken]
	return steps


# A folder that took in a merge ran on the commit before it. In a new one nothing has run yet.
def _first_note(root: Path, *, head: str) -> str:
	before = version_control_py_module.commit_before_merge(root=root)
	return before if before and grove_version_control_py_module.landings(since=before, until=head, root=root) else ""


def install_what_arrived(*, root: Path | None = None) -> dict:
	# Each step runs in a process of its own: an install that rebuilds `.venv` can
	# be rebuilding the one this process runs in, and what follows it has to read
	# the code that arrived.
	root = root or py_bootstrap.GROVE_FOLDER_ROOT
	commit = py_lib_py_module.CommittedFiles(root=root).commit
	note = root / _INSTALLED_COMMIT
	# Written down before the first step. Should a step fail, Git forgets with the next merge where this folder stood.
	if not note.is_file():
		py_lib_py_module.write_whole(note, text=_first_note(root, head=commit))
	installed, dependencies = _run("dependencies", py_script=_INSTALL, root=root)
	if installed is None:
		concepts = [step(
			"concepts", command_line=f"pycli {_PY_SCRIPT} {_CONCEPTS_FLAG}", state=HELD,
			reason="the install did not finish, and the newer code may need what it installs",
		)]
	else:
		concepts = _concepts(root)
	checked, check = _run("check", py_script=_INSTALL, root=root, args=(_CHECK_FLAG,))
	findings = []
	if check["state"] == DONE:
		try:
			findings = dependency_py_module.findings(checked)
		except ValueError as exc:
			checked = None
			check.update(state=FAILED, reason=str(exc))
	steps = [dependencies, *concepts, check]
	report = {
		**verdict(steps, root=root),
		"install_dependencies": installed,
		"check": checked,
		"findings": findings,
		**_artifacts_wanted(root),
	}
	# Last, since an update cut off before its report has more to say.
	if all(taken["state"] != FAILED for taken in steps):
		py_lib_py_module.write_whole(note, text=commit)
	return report


def verdict(steps: list[dict], *, root: Path | None = None) -> dict:
	left = [taken for taken in steps if taken["state"] in _LEFT]
	if not left:
		return {"ok": True, "steps": steps}
	each = "; ".join(f"`{taken['command_line']}` ({taken['reason']})" for taken in left)
	# Whoever reads the reason may stand in another folder.
	whole = f'`pycli -C "{root or py_bootstrap.GROVE_FOLDER_ROOT}" {_PY_SCRIPT}`'
	reason = (
		f"What arrived is in and stays, and this is left, in this order: {each}. "
		f"After clearing the cause, run {whole} to take what is still left."
	)
	return {"ok": False, "steps": steps, "reason": reason}


def _run(name: str, *, py_script: str, root: Path, args: tuple[str, ...] = ()) -> tuple[dict | None, dict]:
	command_line = " ".join(["pycli", py_script, *args])
	try:
		payload = py_cli_py_module.run_py_script(py_script, root=root, args=args)
	except (RuntimeError, OSError) as exc:
		return None, step(name, command_line=command_line, state=FAILED, reason=py_lib_py_module.said(exc))
	return payload, step(name, command_line=command_line, state=DONE)


def _usable_report(report: dict) -> bool:
	if not isinstance(report, dict) or not isinstance(report.get("ok"), bool):
		return False
	if not report["ok"] and not isinstance(report.get("reason"), str):
		return False
	if _step_problem(report.get("steps")):
		return False
	findings = report.get("findings")
	return isinstance(findings, list) and all(
		isinstance(item, dict) and all(isinstance(item.get(key), str) for key in ("name", "status", "detail"))
		for item in findings
	)


# The earlier commit knows how to start the installation, even when the
# commit that arrived changed its steps or the arguments they take.
def install_in_updated_grove(result: dict, *, root: Path | None = None) -> dict:
	report, attempt = _run("installation", py_script=_PY_SCRIPT, root=root or py_bootstrap.GROVE_FOLDER_ROOT)
	if report is None or not _usable_report(report):
		if attempt["state"] == DONE:
			attempt.update(state=FAILED, reason="the installer returned an incomplete report")
		report = {**verdict([attempt], root=root), "findings": []}
	result = {**result, **{key: report[key] for key in _TAKEN_OVER if key in report}}
	if report["ok"]:
		return result
	return {**result, "ok": False, "status": "unfinished", "reason": report["reason"]}


# An update moves the files before it installs. A merge after the noted commit
# came with one that was cut off there, or in which a step failed. Each
# `@Landing` is a merge, so one that arrived by fast-forward shows as well.
def unfinished_since(*, until: str, root: Path | None = None) -> str | None:
	note = (root or py_bootstrap.GROVE_FOLDER_ROOT) / _INSTALLED_COMMIT
	noted = note.read_text(encoding="utf-8") if note.is_file() else ""
	commit = version_control_py_module.commit_of(noted, id_only=True, root=root)
	if commit is None:
		# Nothing is known to have run here, so an installation is due whatever this update brings.
		return until
	if not grove_version_control_py_module.landings(since=commit, until=until, root=root):
		return None
	# The noted commit can sit on another branch than the one now open.
	return version_control_py_module.common_commit(left=commit, right=until, root=root)


def install_after_merge(result: dict, *, root: Path | None = None) -> dict:
	# Asked of the commit the folder held before this update.
	was = unfinished_since(until=result.get("was", result["head"]), root=root)
	if was is not None and result["status"] != "merge_open":
		# The update that was cut off never said what it brought in.
		result = {**result, **grove_version_control_py_module.arriving(result["commit"], head=was, root=root)}
		if result["status"] in ("current", "brought_in"):
			result = grove_version_control_py_module.brought_in(result, old_head=was, root=root)
	return install_in_updated_grove(result, root=root) if result["status"] == "brought_in" else result
