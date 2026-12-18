import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import check_a_grove_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)
	try:
		emit_json(check_a_grove_py_module.check())
		return 0
	except Exception as exc:  # noqa: BLE001 - the report is the diagnostic
		emit_error(f"{type(exc).__name__}: {exc}")
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
