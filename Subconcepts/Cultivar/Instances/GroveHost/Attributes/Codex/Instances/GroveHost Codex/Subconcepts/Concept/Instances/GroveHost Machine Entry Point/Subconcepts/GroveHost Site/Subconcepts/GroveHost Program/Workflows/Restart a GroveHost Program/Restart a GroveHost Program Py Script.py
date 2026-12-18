import shlex
import sys

import py_bootstrap  # noqa: F401
from operating_system_py_module import OperatingSystemError
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import grovehost_machine_entry_point_py_module
import restart_a_grovehost_program_py_module

_PY_SCRIPT = "restart_a_grovehost_program_py_script"


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		orchard = grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command=shlex.join([_PY_SCRIPT, *(sys.argv[1:] if argv is None else argv)]))
		emit_json(restart_a_grovehost_program_py_module.restart_grovehost_program(orchard=orchard, primary_grove=args.primary_grove))
		return 0
	except (ValueError, OperatingSystemError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
