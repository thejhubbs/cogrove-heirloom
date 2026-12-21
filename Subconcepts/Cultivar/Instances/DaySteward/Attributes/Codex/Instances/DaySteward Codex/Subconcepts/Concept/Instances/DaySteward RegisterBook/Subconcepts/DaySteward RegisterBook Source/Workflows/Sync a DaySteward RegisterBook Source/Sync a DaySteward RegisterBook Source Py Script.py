import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import sync_a_daysteward_registerbook_source_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	modes = [bool(args.open), args.check is not None, args.read is not None, args.error is not None]
	if modes.count(True) != 1:
		emit_error(
			"Give exactly one of `--open` to open a read, `--check` to check what it decided, "
			"`--read` to close it with what it decided, or `--error` to note that it failed."
		)
		return 1

	try:
		if args.open:
			result = sync_a_daysteward_registerbook_source_py_module.open_read(args.source)
		elif args.check is not None:
			result = sync_a_daysteward_registerbook_source_py_module.check_read(
				args.source, read=args.check
			)
		elif args.read is not None:
			result = sync_a_daysteward_registerbook_source_py_module.close_read(
				args.source, read=args.read
			)
		else:
			result = sync_a_daysteward_registerbook_source_py_module.fail_read(
				args.source, error=args.error
			)
	except (RuntimeError, ValueError) as exc:
		emit_error(str(exc))
		return 1

	emit_json(result)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
