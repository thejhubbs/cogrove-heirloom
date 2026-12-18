import importlib
from collections.abc import Callable
from pathlib import Path

import py_bootstrap

import create_a_grove_py_module
import py_lib_py_module
import system_probe_py_module
import version_control_py_module


# The state a step ends in. A step that failed, or that was held back, is left
# for whoever reads the report.
DONE = "done"
NOT_NEEDED = "not_needed"
FAILED = "failed"
HELD = "held"
_LEFT = (FAILED, HELD)

_HOOK = "Grove Arrival Cultivar Hook"
_PY_SCRIPT = "install_what_arrived_py_script"
_CULTIVARS_FLAG = "--cultivars"
_INSTALL = "install_dependencies_py_script"
_CHECK = "check_a_grove_py_script"
_CHECK_OK = "ok"
# How long the words of a `@Command - Run` run before they are cut.
_SAID = 400


def step(name: str, *, command_line: str, state: str, reason: str | None = None, **extra: object) -> dict:
	taken: dict = {"step": name, "state": state, "command_line": command_line}
	if reason is not None:
		taken["reason"] = reason
	return {**taken, **extra}


def said(exc: BaseException) -> str:
	words = " ".join(str(exc).split()) or type(exc).__name__
	return words if len(words) <= _SAID else f"{words[:_SAID]}..."


# ---------------------------------------------------------------------------
# Each `@Cultivar`
# ---------------------------------------------------------------------------

def _filed() -> list[str]:
	payload = system_probe_py_module.probe_system(
		facet=["spec"],
		concept_kind=["instance"],
		parent_concept=_HOOK,
	)
	return sorted(record["concept"] for record in payload["system_probe_records"])


def install_cultivars() -> list[dict]:
	steps: list[dict] = []
	for concept in _filed():
		try:
			py_module = importlib.import_module(py_lib_py_module.identifier_from_concept(concept) + "_py_module")
			steps.extend(py_module.install())
		except Exception as exc:  # noqa: BLE001 - one that fails is reported, and every other still runs
			steps.append(step(concept, command_line=f"pycli {_PY_SCRIPT} {_CULTIVARS_FLAG}", state=FAILED, reason=said(exc)))
	return steps


# ---------------------------------------------------------------------------
# The whole of it
# ---------------------------------------------------------------------------

def install_what_arrived(*, root: Path | None = None, run_in_grove: Callable[..., dict] | None = None) -> dict:
	# Each step runs in a process of its own: an install that rebuilds `.venv` can
	# be rebuilding the one this process runs in, and what follows it has to read
	# the code that arrived.
	root = py_bootstrap.GROVE_FOLDER_ROOT if root is None else root
	run = run_in_grove or create_a_grove_py_module.run_py_script
	installed, dependencies = _run(run, name="dependencies", py_script=_INSTALL, root=root)
	if installed is None:
		cultivars = [
			step(
				"cultivars",
				command_line=f"pycli {_PY_SCRIPT} {_CULTIVARS_FLAG}",
				state=HELD,
				reason="the install did not finish, and the newer code may need what it installs",
			)
		]
	else:
		ran, taken = _run(run, name="cultivars", py_script=_PY_SCRIPT, root=root, args=(_CULTIVARS_FLAG,))
		cultivars = [taken] if ran is None else list(ran.get("steps", []))
	checked, check = _run(run, name="check", py_script=_CHECK, root=root)
	steps = [dependencies, *cultivars, check]
	return {
		**verdict(steps),
		"install_dependencies": installed,
		"check": checked,
		"findings": [found for found in (checked or {}).get("checks", []) if found["status"] != _CHECK_OK],
	}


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


def install_after_merge(result: dict, *, root: Path | None = None, run_in_grove: Callable[..., dict] | None = None) -> dict:
	if result["status"] != "brought_in":
		return result
	before = set(version_control_py_module.uncommitted_paths(root=root))
	arrived = install_what_arrived(root=root, run_in_grove=run_in_grove)
	report = {
		**result,
		"steps": arrived["steps"],
		"findings": arrived["findings"],
		# What a step wrote that git lists. What it listed before is someone else's.
		"left_changed": sorted(set(version_control_py_module.uncommitted_paths(root=root)) - before),
	}
	if arrived["ok"]:
		return report
	return {**report, "ok": False, "status": "unfinished", "reason": arrived["reason"]}
