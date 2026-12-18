import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import build_a_daysteward_brief_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)
	emit_json(build_a_daysteward_brief_py_module.build_brief())
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
