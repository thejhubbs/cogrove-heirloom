import json
from collections.abc import Callable
from pathlib import Path

import py_bootstrap

import create_a_grove_py_module
import dependency_py_module
import heading_hook_py_module
import orchard_py_module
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
_PHASE_FLAG = "--phase"
_INSTALL = "install_dependencies_py_script"
_CHECK_FLAG = "--check"
# How long the words of a `@Command - Run` run before they are cut. A message
# usually ends with its cause, so a cut keeps more of the end than the start.
_SAID = 400
_SAID_START = _SAID // 3


def step(name: str, *, command_line: str, state: str, reason: str | None = None, **extra: object) -> dict:
	taken: dict = {"step": name, "state": state, "command_line": command_line}
	if reason is not None:
		taken["reason"] = reason
	return {**taken, **extra}


def said(exc: BaseException) -> str:
	return _short_reason(str(exc).strip() or type(exc).__name__)


def _short_reason(reason: str) -> str:
	words = " ".join(reason.split())
	if len(words) <= _SAID:
		return words
	return f"{words[:_SAID_START]} ... {words[_SAID_START - _SAID:]}"


# ---------------------------------------------------------------------------
# Each Participating `@Concept`
# ---------------------------------------------------------------------------

def _step_problem(steps: list) -> str | None:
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


def install_concepts(*, phase: str | None = None) -> list[dict]:
	if phase not in (None, "before", "after"):
		raise ValueError("Choose before or after dependencies")
	args = "--concepts" if phase is None else f"{_PHASE_FLAG} {phase}"

	def respond(section, _):
		# Decide before importing a module that may need the new packages.
		before = section.get("answer", "").splitlines()[:1] == ["### Before Dependencies"]
		if phase is not None and before != (phase == "before"):
			return []
		return heading_hook_py_module.consumer_module(section).install()

	def failed(response):
		name = response.section["concept"] if response.section is not None else response.reference
		return step(name, command_line=f"pycli {_PY_SCRIPT} {args}", state=FAILED, reason=_short_reason(response.error))

	hook = heading_hook_py_module.Hook(
		reference=_RUNS_WHEN_WORK_ARRIVES, respond=respond, on_error="fail", problem=_step_problem,
	)
	return hook.gather(report_error=failed)


# ---------------------------------------------------------------------------
# The whole of it
# ---------------------------------------------------------------------------

def _artifacts_wanted(root: Path) -> dict:
	# Read from the templates that arrived. A template the reader turns back
	# is the gate's to report, and costs the sync nothing else.
	try:
		named = stub_artifacts_py_module.named_artifacts(root=root)
	except Exception as exc:  # noqa: BLE001 - reported, and the rest of the report stands
		return {"artifacts_wanted": [], "artifacts_error": f"{type(exc).__name__}: {exc}"}
	return {"artifacts_wanted": [rel for rel in named if not (root / rel).is_file()]}


def _phase(run: Callable[..., dict], *, root: Path, phase: str) -> list[dict]:
	name = "preparation" if phase == "before" else "concepts"
	report, taken = _run(run, name=name, py_script=_PY_SCRIPT, root=root, args=(_PHASE_FLAG, phase))
	if report is None:
		return [taken]
	steps = report.get("steps")
	if not isinstance(steps, list) or _step_problem(steps) or report.get("ok") is not verdict(steps)["ok"]:
		taken.update(state=FAILED, reason="the installer returned an incomplete list of steps")
		return [taken]
	return steps


def install_what_arrived(*, root: Path | None = None, run_in_grove: Callable[..., dict] | None = None) -> dict:
	# Each step runs in a process of its own: an install that rebuilds `.venv` can
	# be rebuilding the one this process runs in, and what follows it has to read
	# the code that arrived.
	root = py_bootstrap.GROVE_FOLDER_ROOT if root is None else root
	run = run_in_grove or create_a_grove_py_module.run_py_script
	preparation = _phase(run, root=root, phase="before")
	if verdict(preparation)["ok"]:
		installed, dependencies = _run(run, name="dependencies", py_script=_INSTALL, root=root)
	else:
		installed = None
		dependencies = step(
			"dependencies", command_line=f"pycli {_INSTALL}", state=HELD,
			reason="the declarations for this machine could not be prepared",
		)
	if installed is None:
		concepts = [step(
			"concepts", command_line=f"pycli {_PY_SCRIPT} {_PHASE_FLAG} after", state=HELD,
			reason="the install did not finish, and the newer code may need what it installs",
		)]
	else:
		concepts = _phase(run, root=root, phase="after")
	checked, check = _run(run, name="check", py_script=_INSTALL, root=root, args=(_CHECK_FLAG,))
	findings = []
	if check["state"] == DONE:
		try:
			findings = dependency_py_module.findings(checked)
		except ValueError as exc:
			checked = None
			check.update(state=FAILED, reason=said(exc))
	steps = [*preparation, dependencies, *concepts, check]
	report = {
		**verdict(steps),
		"install_dependencies": installed,
		"check": checked,
		"findings": findings,
	}
	if not report["ok"]:
		report["reason"] += f". After clearing the cause, retry `pycli {_PY_SCRIPT}` so this commit chooses the steps."
	orchard = orchard_py_module.orchard_of(root)
	if orchard is not None and root == orchard_py_module.heirloom_folder(orchard):
		report.update(_artifacts_wanted(root))
	return report


def verdict(steps: list[dict]) -> dict:
	left = [taken for taken in steps if taken["state"] in _LEFT]
	if not left:
		return {"ok": True, "steps": steps}
	each = "; ".join(f"`{taken['command_line']}` ({taken['reason']})" for taken in left)
	return {"ok": False, "steps": steps, "reason": f"What arrived is in and stays, and this is left, in this order: {each}"}


def _run(
	run: Callable[..., dict], *, name: str, py_script: str, root: Path, args: tuple[str, ...] = ()
) -> tuple[dict | None, dict]:
	command_line = " ".join(["pycli", py_script, *args])
	try:
		payload = run(py_script, root=root, args=args)
	except (RuntimeError, OSError) as exc:
		return None, step(name, command_line=command_line, state=FAILED, reason=said(exc))
	return payload, step(name, command_line=command_line, state=DONE)


def _usable_report(report: dict) -> bool:
	if not isinstance(report, dict) or not isinstance(report.get("ok"), bool):
		return False
	if not report["ok"] and not isinstance(report.get("reason"), str):
		return False
	if not isinstance(report.get("steps"), list) or _step_problem(report["steps"]) is not None:
		return False
	findings = report.get("findings")
	return isinstance(findings, list) and all(
		isinstance(item, dict) and all(isinstance(item.get(key), str) for key in ("name", "status", "detail"))
		for item in findings
	)


# The earlier commit knows how to start the installation, even when the
# commit that arrived changed its steps or the arguments they take.
def install_in_updated_grove(
	*, root: Path | None = None, run_in_grove: Callable[..., dict] | None = None,
) -> dict:
	run = run_in_grove or create_a_grove_py_module.run_py_script
	report, attempt = _run(run, name="installation", py_script=_PY_SCRIPT, root=root or py_bootstrap.GROVE_FOLDER_ROOT)
	if report is not None and _usable_report(report):
		return report
	if attempt["state"] == DONE:
		attempt.update(state=FAILED, reason="the installer returned an incomplete report")
	return {**verdict([attempt]), "findings": []}


def install_after_merge(result: dict, *, root: Path | None = None, run_in_grove: Callable[..., dict] | None = None) -> dict:
	if result["status"] != "brought_in":
		return result
	before = set(version_control_py_module.uncommitted_paths(root=root))
	arrived = install_in_updated_grove(root=root, run_in_grove=run_in_grove)
	report = {
		**result,
		"steps": arrived["steps"],
		"findings": arrived["findings"],
		# Leave out unfinished work already in the folder when the step started.
		"left_changed": sorted(set(version_control_py_module.uncommitted_paths(root=root)) - before),
	}
	if arrived["ok"]:
		return report
	return {**report, "ok": False, "status": "unfinished", "reason": arrived["reason"]}
