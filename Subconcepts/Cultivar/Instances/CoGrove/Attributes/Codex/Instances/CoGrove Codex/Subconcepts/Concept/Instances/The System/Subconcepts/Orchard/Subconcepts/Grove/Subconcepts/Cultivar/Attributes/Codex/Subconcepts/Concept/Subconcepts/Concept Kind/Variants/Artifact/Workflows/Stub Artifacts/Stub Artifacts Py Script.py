import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import mdai_file_py_module
import stub_artifacts_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)
	try:
		emit_json(stub_artifacts_py_module.stub_artifacts())
		return 0
	except (RuntimeError, OSError, mdai_file_py_module.MdaiError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
