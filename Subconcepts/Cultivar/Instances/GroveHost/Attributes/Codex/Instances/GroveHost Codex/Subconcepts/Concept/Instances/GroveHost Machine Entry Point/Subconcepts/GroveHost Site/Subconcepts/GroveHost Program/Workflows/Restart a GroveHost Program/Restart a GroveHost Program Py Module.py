import subprocess
from collections.abc import Callable
from pathlib import Path

import grovehost_program_py_module
import operating_system_service_py_module
import orchard_py_module


def restart_grovehost_program(
	*,
	orchard: Path,
	primary_grove: str,
	run: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict:
	target = orchard_py_module.grove_named(orchard, name=primary_grove)
	kind = grovehost_program_py_module.service_kind(orchard)
	if not operating_system_service_py_module.service_is_kept(kind, grove=target):
		raise ValueError(
			f"{primary_grove} runs no `@GroveHost Program` to restart. The sync runs one for a `@Grove` that is served and declares a `@GroveHost Program`."
		)
	operating_system_service_py_module.restart_service(kind, grove=target, run=run)
	return {
		"primary_grove": target.name,
		"unit": operating_system_service_py_module.service_name(kind, grove=target),
		"running": operating_system_service_py_module.service_runs(kind, grove=target, run=run),
	}
