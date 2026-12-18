import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import update_a_daysteward_reminder_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		reminder = update_a_daysteward_reminder_py_module.update_reminder(args.id, changes=args.changes)
	except ValueError as exc:
		emit_error(str(exc))
		return 1

	emit_json({"reminder": reminder})
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
