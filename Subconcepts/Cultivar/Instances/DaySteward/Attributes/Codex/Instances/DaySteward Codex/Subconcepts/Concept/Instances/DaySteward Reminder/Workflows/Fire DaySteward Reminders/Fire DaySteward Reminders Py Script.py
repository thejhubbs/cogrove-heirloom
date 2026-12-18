import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import fire_daysteward_reminders_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)

	try:
		fired = fire_daysteward_reminders_py_module.fire_reminders()
	except ValueError as exc:
		emit_error(str(exc))
		return 1

	emit_json(fired)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
