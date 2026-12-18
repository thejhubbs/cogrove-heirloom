import getpass
import os
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import grovehost_machine_entry_point_py_module
import operating_system_py_module
import operating_system_service_py_module
import py_lib_py_module


_OK = "ok"
_LACKING = "lacking"


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _result(name: str, *, lacking: bool, detail: str) -> dict:
	return {"name": name, "status": _LACKING if lacking else _OK, "detail": detail}


def _answer(argv: Sequence[str], *, run: Callable[..., subprocess.CompletedProcess[str]]) -> str | None:
	# A `@Command` found on PATH can be one that does not run here, so only an exit
	# of 0 is an answer.
	result = run(argv)
	return result.stdout.strip() if result.returncode == 0 else None


def _check_caddy(run: Callable[..., subprocess.CompletedProcess[str]]) -> dict:
	answer = _answer(["caddy", "--version"], run=run)
	if answer is None:
		return _result("caddy", lacking=True, detail="the `@Command` `caddy` does not answer")
	return _result("caddy", lacking=False, detail=answer)


def _check_service(run: Callable[..., subprocess.CompletedProcess[str]]) -> dict:
	name = "service"
	service = grovehost_machine_entry_point_py_module.CADDY_SERVICE
	try:
		state = operating_system_service_py_module.service_state(service, run=run)
	except operating_system_py_module.OperatingSystemError as exc:
		return _result(name, lacking=True, detail=f"{exc}, and the entry point runs as a service")
	if not state["installed"]:
		return _result(name, lacking=True, detail=f"there is no service `{service}`, which the `caddy` package installs")
	running = "runs" if state["running"] else "does not run"
	starts = "starts" if state["starts_with_machine"] else "does not start"
	return _result(
		name,
		lacking=not (state["running"] and state["starts_with_machine"]),
		detail=f"the service `{service}` {running}, and {starts} with the `@Machine`",
	)


def _check_main_config(path: Path, *, address: str) -> dict:
	name = "main config"
	if not path.is_file():
		return _result(name, lacking=True, detail=f"{path} is missing")
	differs = path.read_bytes() != grovehost_machine_entry_point_py_module.main_config(address).encode("utf-8")
	return _result(
		name,
		lacking=differs,
		detail=f"{path} {'differs from' if differs else 'is'} the main config `{address}` calls for",
	)


def _check_grovehost_machine_entry_point_site_config_folder(path: Path) -> dict:
	name = "site config folder"
	if not path.is_dir():
		return _result(name, lacking=True, detail=f"{path} is missing")
	# `@The User` writes each `@GroveHost Machine Entry Point - Site Config` there, and takes no root to do it.
	if path.stat().st_uid != os.getuid():
		return _result(name, lacking=True, detail=f"{path} belongs to another user")
	return _result(name, lacking=False, detail=f"{path} is `@The User`'s own")


def _machine_file_checks(
	*, orchard: Path, user: str, system_folder: Path | None, run: Callable[..., subprocess.CompletedProcess[str]]
) -> tuple[list[dict], list[dict]]:
	try:
		machine_files = grovehost_machine_entry_point_py_module.machine_files(orchard, user=user, system_folder=system_folder)
	except (ValueError, operating_system_py_module.OperatingSystemError) as exc:
		return [], [_result("machine files", lacking=True, detail=str(exc))]
	checks = []
	for machine_file in machine_files:
		lacks = operating_system_service_py_module.install_file_lacks(machine_file, run=run)
		checks.append(
			_result(machine_file["name"], lacking=lacks is not None, detail=lacks or f"{machine_file['path']} is as the install writes it")
		)
	return machine_files, checks


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def entry_point_report(
	*,
	orchard: Path,
	address: str,
	config_folder: Path | None = None,
	system_folder: Path | None = None,
	user: str | None = None,
	run: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict:
	run = run or py_lib_py_module.run_command_line
	checks = [_check_caddy(run), _check_service(run)]
	report = {
		"ok": False,
		"orchard": str(orchard),
		"address": address,
		"main_config": None,
		"main_config_path": None,
		"grovehost_machine_entry_point_site_config_folder": None,
		"machine_files": [],
		"checks": checks,
	}
	try:
		main_config = grovehost_machine_entry_point_py_module.main_config(address)
		main_config_path = grovehost_machine_entry_point_py_module.main_config_path(config_folder=config_folder)
		site_config_folder = grovehost_machine_entry_point_py_module.site_config_folder(config_folder=config_folder)
	except operating_system_py_module.OperatingSystemError:
		# The service check has said that this `@Operating System` keeps no service, and
		# where it keeps none there is no place for a file of the entry point.
		return report
	checks += [
		_check_main_config(main_config_path, address=address),
		_check_grovehost_machine_entry_point_site_config_folder(site_config_folder),
	]
	machine_files, machine_file_checks = _machine_file_checks(
		orchard=orchard, user=user or getpass.getuser(), system_folder=system_folder, run=run
	)
	checks += machine_file_checks
	return {
		**report,
		"ok": all(check["status"] == _OK for check in checks),
		"main_config": main_config,
		"main_config_path": str(main_config_path),
		"grovehost_machine_entry_point_site_config_folder": str(site_config_folder),
		"machine_files": machine_files,
	}
