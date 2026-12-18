import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import sync_probe_caches_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)

	emit_json(sync_probe_caches_py_module.generate_all())
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
