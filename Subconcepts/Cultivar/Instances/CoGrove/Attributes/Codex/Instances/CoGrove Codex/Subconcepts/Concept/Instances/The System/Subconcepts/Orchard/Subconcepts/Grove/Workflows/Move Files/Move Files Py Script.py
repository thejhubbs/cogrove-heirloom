import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import move_files_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		payload = move_files_py_module.perform_move_and_regenerate(
			old_path=args.old_path,
			new_path=args.new_path,
		)
	except ValueError as exc:
		emit_error(str(exc))
		return 1

	emit_json(payload)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
