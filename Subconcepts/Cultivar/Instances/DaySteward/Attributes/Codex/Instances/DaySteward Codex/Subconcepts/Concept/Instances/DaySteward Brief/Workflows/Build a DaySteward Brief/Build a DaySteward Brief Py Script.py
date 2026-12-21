import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import build_a_daysteward_brief_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		if args.finish is not None:
			result = build_a_daysteward_brief_py_module.finish_brief(args.finish)
		else:
			result = build_a_daysteward_brief_py_module.build_brief()
	except (OSError, RuntimeError, ValueError) as exc:
		emit_error(str(exc))
		return 1
	emit_json(result)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
