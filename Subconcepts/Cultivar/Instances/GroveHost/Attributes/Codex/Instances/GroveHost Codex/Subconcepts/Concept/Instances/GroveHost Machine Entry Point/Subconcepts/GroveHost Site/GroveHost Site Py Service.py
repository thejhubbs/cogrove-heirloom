import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import grovehost_site_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)
	try:
		grovehost_site_py_module.serve()
		return 0
	except (ValueError, OSError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
