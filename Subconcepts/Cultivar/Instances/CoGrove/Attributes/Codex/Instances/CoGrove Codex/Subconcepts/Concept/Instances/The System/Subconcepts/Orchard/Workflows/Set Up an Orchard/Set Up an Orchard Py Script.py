import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import set_up_an_orchard_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		emit_json(set_up_an_orchard_py_module.start(purpose=args.purpose))
		return 0
	except (OSError, RuntimeError, ValueError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
