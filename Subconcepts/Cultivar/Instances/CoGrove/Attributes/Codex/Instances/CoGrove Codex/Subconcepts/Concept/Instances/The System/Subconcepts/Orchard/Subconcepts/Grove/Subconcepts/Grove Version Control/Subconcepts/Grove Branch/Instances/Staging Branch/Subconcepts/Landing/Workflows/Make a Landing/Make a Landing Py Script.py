import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_result, run_main
from py_script_wrapper_py_module import pycli_parser
import make_a_landing_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		result = make_a_landing_py_module.make_a_landing(name=args.name, title=args.title, summary=args.summary)
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1

	return emit_result(result)


if __name__ == "__main__":
	sys.exit(run_main(main))
