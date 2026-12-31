import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_result, run_main
from py_script_wrapper_py_module import pycli_parser
import bring_staging_in_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	if args.open + args.conclude + args.abort > 1:
		emit_error("pass one of --open, --conclude and --abort")
		return 1
	try:
		if args.conclude:
			result = bring_staging_in_py_module.conclude_merge()
		elif args.abort:
			result = bring_staging_in_py_module.abort_merge()
		else:
			result = bring_staging_in_py_module.bring_staging_in(open_merge=args.open)
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1

	return emit_result(result)


if __name__ == "__main__":
	sys.exit(run_main(main))
