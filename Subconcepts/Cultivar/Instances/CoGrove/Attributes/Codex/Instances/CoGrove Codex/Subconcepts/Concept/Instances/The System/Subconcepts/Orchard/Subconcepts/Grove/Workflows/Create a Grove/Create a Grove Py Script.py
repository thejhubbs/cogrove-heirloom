import sys
from pathlib import Path

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import create_a_grove_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		emit_json(
			create_a_grove_py_module.plant(
				Path(args.destination),
				source=args.source,
				run_move_test=not args.no_move_test,
			)
		)
		return 0
	except create_a_grove_py_module.CreateAGroveError as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
