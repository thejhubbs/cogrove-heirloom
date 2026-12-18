import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import check_for_forbidden_words_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	emit_json({
		"forbidden_words": check_for_forbidden_words_py_module.check_for_forbidden_words(
			args.paths
		),
	})
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
