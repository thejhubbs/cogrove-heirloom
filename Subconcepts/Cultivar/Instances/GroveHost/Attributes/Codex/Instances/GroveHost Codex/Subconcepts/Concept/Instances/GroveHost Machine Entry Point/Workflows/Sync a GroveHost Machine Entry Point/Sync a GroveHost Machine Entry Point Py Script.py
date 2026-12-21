import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import grovehost_machine_entry_point_py_module
import artifact_history_py_module
import sync_a_grovehost_machine_entry_point_py_module

_PY_SCRIPT = "sync_a_grovehost_machine_entry_point_py_script"


def _address() -> str:
	# An `@Orchard` whose committed `@GroveHost Machine Entry Point Artifact` is unfilled has no entry
	# point to sync to.
	try:
		return grovehost_machine_entry_point_py_module.orchard_address()
	except ValueError as exc:
		raise ValueError(
			f"{exc} `@Install a GroveHost Machine Entry Point` comes next, and `@Sync a GroveHost Machine Entry Point` runs after it."
		) from None


@artifact_history_py_module.one_snapshot()
def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)
	try:
		orchard = grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command=_PY_SCRIPT)
		emit_json(sync_a_grovehost_machine_entry_point_py_module.sync_grovehost_machine_entry_point(orchard=orchard, address=_address()))
		return 0
	except (ValueError, RuntimeError, OSError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
