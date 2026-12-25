from pathlib import Path

import py_bootstrap

import operating_system_timer_py_module
import py_lib_py_module

_TICK_PY_SCRIPT = "local_cron_tick_py_script"
_TIMER_NAME = "CoGrove Local Cron:"

def _require_primary_grove(root: Path) -> None:
	# A tick in a `@Work Grove` would be a second scheduler, firing each schedule again.
	if py_lib_py_module.is_work_grove(root=root):
		grove = py_lib_py_module.primary_grove_folder(root=root)
		raise ValueError(
			f"{root} is a `@Work Grove`, and `@Local Cron` runs for the `@Grove - Primary` alone: {grove}. "
			f'Its switch is turned on there: pycli -C "{grove}" local_cron_switch_py_script on'
		)

def _timer_name(root: Path) -> str:
	return f"{_TIMER_NAME} {root}"

# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------

def switch_state(*, root: Path | None = None) -> dict:
	# The timer is found again by this path, so every spelling of one `@Grove` has
	# to come out the same.
	name = _timer_name(Path(root or py_bootstrap.GROVE_FOLDER_ROOT).resolve())
	on = operating_system_timer_py_module.timer_is_on(name)
	return {"on": on, "name": name, "state": "on" if on else "off"}

def set_switch(*, on: bool, root: Path | None = None) -> dict:
	root = Path(root or py_bootstrap.GROVE_FOLDER_ROOT).resolve()
	if on:
		_require_primary_grove(root)
		python = root / ".venv/bin/python"
		launcher = root / ".venv/bin/pycli_launcher.py"
		for path in (python, launcher):
			if not path.is_file():
				raise ValueError(f"{path} not found. Run install_dependencies_py_script.")
		operating_system_timer_py_module.turn_timer_on(
			_timer_name(root),
			folder=root,
			command_line=[str(python), "-I", str(launcher), _TICK_PY_SCRIPT],
		)
	else:
		operating_system_timer_py_module.turn_timer_off(_timer_name(root))
	return switch_state(root=root)
