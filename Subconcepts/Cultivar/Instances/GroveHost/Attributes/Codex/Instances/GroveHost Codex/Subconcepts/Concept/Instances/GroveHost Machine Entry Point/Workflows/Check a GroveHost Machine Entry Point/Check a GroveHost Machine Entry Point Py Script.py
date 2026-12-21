import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import check_a_grovehost_machine_entry_point_py_module
import grovehost_machine_entry_point_py_module

_PY_SCRIPT = "check_a_grovehost_machine_entry_point_py_script"


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)
	try:
		orchard = grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command=_PY_SCRIPT)
		address = grovehost_machine_entry_point_py_module.orchard_address()
	except (ValueError, RuntimeError, OSError) as exc:
		emit_error(str(exc))
		return 1
	emit_json(check_a_grovehost_machine_entry_point_py_module.entry_point_report(orchard=orchard, address=address))
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
