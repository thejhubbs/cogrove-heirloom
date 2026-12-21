import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import delete_a_daysteward_registerbook_source_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		deleted = delete_a_daysteward_registerbook_source_py_module.delete_source(args.source)
	except (RuntimeError, ValueError) as exc:
		emit_error(str(exc))
		return 1

	emit_json(deleted)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
