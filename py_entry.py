"""Entry point for the ``pycli`` CLI — the copy this `@Grove` holds.

Never installed. Run as ``python py_entry.py <py_cli_command>`` from the `@Grove`
`@Folder - Root`, or through the installed ``pycli`` launcher
(``pycli_launcher.py``), which locates this file from the current
directory and runs it. The interpreter of the `@Grove` is
``.venv/bin/python``. When this process is not that interpreter and the
file exists, this module starts a child under it and returns the
child's exit code.

A Python older than the floor ``.python-version`` holds is told so before
anything else runs. Then ``py_bootstrap`` is imported — a sibling
file, so the import resolves from this file's own directory with
nothing on the `@Machine` pointing here. The bootstrap registers every
`@Py Module` and `@Py Script` by its Programmatic Name, so the dispatcher is a bare
registry import (``py_cli_py_module``) and dispatch is a direct
``dispatch()`` call — no path discovery, no ``importlib`` loader.
"""

import json
import os
import subprocess
import sys
from pathlib import Path


def below_the_floor(version: tuple, *, floor_text: str) -> str:
	# What a Python older than the floor is told, and nothing for a Python
	# that is new enough.
	floor = tuple(int(part) for part in floor_text.strip().split(".")[:2])
	if tuple(version[:2]) >= floor:
		return ""
	return (
		"this is Python {0}, and this `@Grove` needs Python {1} or newer; the `@Instance` "
		"of the `@Operating System` of this `@Machine` says how to install one"
	).format(".".join(str(part) for part in version[:3]), ".".join(str(part) for part in floor))


# From the top of the file to the call below, each line is one a Python 3 of
# any age runs, and the call comes before anything of the `@Grove` is imported.
# The rest of this file, and each file it imports, ends an older Python in a
# traceback that names no floor.
def _refuse_an_old_python() -> None:
	floor_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".python-version")
	try:
		with open(floor_file) as held:
			said = below_the_floor(tuple(sys.version_info), floor_text=held.read())
	except (OSError, ValueError):
		return
	if said:
		# As `emit_error` prints it, which is not imported yet.
		print(json.dumps({"error": said}, indent=2))
		sys.exit(1)


_refuse_an_old_python()

import py_bootstrap  # noqa: E402

import py_cli_py_module  # noqa: E402
from py_lib_py_module import configure_utf8_stdout, emit_error  # noqa: E402


_INSTALL_PY_SCRIPT = "install_dependencies_py_script"
# Each `@Py Script` that runs on the Python of the `@Machine` when `.venv` is missing:
# file the local requirements, check the folder or create the environment.
_NO_VENV_PY_SCRIPTS = (_INSTALL_PY_SCRIPT, "check_a_grove_py_script", "operating_system_py_script")


def venv_python(root: Path) -> Path | None:
	# Same path as `pycli_launcher.py` and Install Dependencies.
	candidate = root / ".venv/bin/python"
	return candidate if candidate.is_file() else None


def same_interpreter(*, left: Path, right: Path) -> bool:
	return os.path.abspath(left) == os.path.abspath(right)


def interpreter_action(root: Path, *, executable: Path, argv: list[str]) -> str:
	# `rerun` into `.venv`, `refuse` when it is missing, or `continue`.
	venv = venv_python(root)
	if venv is not None and not same_interpreter(left=executable, right=venv):
		return "rerun"
	if venv is None and (not argv or argv[0] not in _NO_VENV_PY_SCRIPTS):
		return "refuse"
	return "continue"


def main(argv: list[str] | None = None) -> int:
	configure_utf8_stdout()
	args = list(sys.argv[1:] if argv is None else argv)
	root = py_bootstrap.GROVE_FOLDER_ROOT
	action = interpreter_action(root, executable=Path(sys.executable), argv=args)
	if action == "rerun":
		venv = venv_python(root)
		assert venv is not None
		completed = subprocess.run(
			[str(venv), str(Path(__file__).resolve()), *args]
		)
		return completed.returncode
	if action == "refuse":
		emit_error(
			"no .venv in this `@Grove`; run install_dependencies_py_script"
		)
		return 1
	return py_cli_py_module.dispatch(args)


if __name__ == "__main__":
	sys.exit(main())
