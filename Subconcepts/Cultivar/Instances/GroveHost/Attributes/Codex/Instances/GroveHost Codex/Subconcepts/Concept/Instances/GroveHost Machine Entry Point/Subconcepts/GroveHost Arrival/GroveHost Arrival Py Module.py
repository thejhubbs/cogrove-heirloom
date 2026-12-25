from collections.abc import Callable
from pathlib import Path

import py_bootstrap

import create_a_grove_py_module
import grovehost_machine_entry_point_py_module
import install_what_arrived_py_module
import orchard_py_module
import py_lib_py_module


_SYNC = "sync_a_grovehost_machine_entry_point_py_script"
_RESTART = "restart_a_grovehost_program_py_script"
_DONE = install_what_arrived_py_module.DONE
_NOT_NEEDED = install_what_arrived_py_module.NOT_NEEDED
_FAILED = install_what_arrived_py_module.FAILED
_HELD = install_what_arrived_py_module.HELD
_step = install_what_arrived_py_module.step


def install(*, run_in_grove: Callable[..., dict] | None = None) -> list[dict]:
	run = run_in_grove or create_a_grove_py_module.run_py_script
	grove = py_bootstrap.GROVE_FOLDER_ROOT
	orchard = _serving_orchard()
	heirloom = orchard_py_module.heirloom_folder(orchard) if orchard is not None else None
	target = grove.relative_to(orchard).as_posix() if orchard is not None else grove.name
	# `@GroveHost Machine Entry Point Standard - Operates from Heirloom`
	where = f' -C "{heirloom}"' if heirloom is not None and heirloom != grove else ""
	sites_line = f"pycli{where} {_SYNC}"
	program_line = f'pycli{where} {_RESTART} --primary-grove "{target}"'
	if heirloom is None:
		return [_step("grovehost_sites", command_line=sites_line, state=_NOT_NEEDED), _step("grovehost_program", command_line=program_line, state=_NOT_NEEDED)]
	try:
		synced = run(_SYNC, root=heirloom)
		refused = None if synced.get("ok") else str(
			synced.get("detail") or "no `@GroveHost Machine Entry Point - Site Config` landed, or Caddy did not reload"
		)
	except RuntimeError as exc:
		synced, refused = {}, install_what_arrived_py_module.said(exc)
	if refused is not None:
		return [
			_step("grovehost_sites", command_line=sites_line, state=_FAILED, reason=refused),
			_step("grovehost_program", command_line=program_line, state=_HELD,
				reason="the sync before it did not finish, so whether the `@Grove` runs a `@GroveHost Program` was not read",
			),
		]
	return [_step("grovehost_sites", command_line=sites_line, state=_DONE), _program(synced, grove=grove, target=target, heirloom=heirloom, command_line=program_line, run=run)]


def _serving_orchard() -> Path | None:
	# The `@Orchard` whose `@Heirloom` has an entry point. A `@Work Grove` is not
	# served, and an `@Artifact` that cannot be read is the entry point's own trouble.
	_, orchard = orchard_py_module.orchard_place()
	if orchard is None or py_lib_py_module.is_work_grove():
		return None
	heirloom = orchard_py_module.heirloom_folder(orchard)
	try:
		grovehost_machine_entry_point_py_module.orchard_address(root=heirloom)
	except Exception:  # noqa: BLE001 - whatever the `@Artifact` says, what arrived still stands
		return None
	return orchard


def _program(synced: dict, *, grove: Path, target: str, heirloom: Path, command_line: str, run: Callable[..., dict]) -> dict:
	name = "grovehost_program"
	entry = next((served for served in synced.get("groves", []) if served.get("root") == str(grove)), {})
	unit = entry.get("unit")
	if not unit:
		return _step(name, command_line=command_line, state=_NOT_NEEDED)
	# A running listener picks up the commit on the next request. Restarting
	# it here would cut off the route still answering the previous one.
	if entry.get("running"):
		if not entry.get("port_answered"):
			return _step(name, command_line=command_line, state=_FAILED, reason=f"{unit} is running but its service did not answer", unit=unit)
		return _step(name, command_line=command_line, state=_DONE, unit=unit)
	try:
		restarted = run(_RESTART, root=heirloom, args=["--primary-grove", target])
	except RuntimeError as exc:
		return _step(name, command_line=command_line, state=_FAILED, reason=install_what_arrived_py_module.said(exc), unit=unit)
	if not restarted.get("running"):
		return _step(name, command_line=command_line, state=_FAILED, reason=f"{unit} was restarted and is not running", unit=unit)
	return _step(name, command_line=command_line, state=_DONE, unit=unit)
