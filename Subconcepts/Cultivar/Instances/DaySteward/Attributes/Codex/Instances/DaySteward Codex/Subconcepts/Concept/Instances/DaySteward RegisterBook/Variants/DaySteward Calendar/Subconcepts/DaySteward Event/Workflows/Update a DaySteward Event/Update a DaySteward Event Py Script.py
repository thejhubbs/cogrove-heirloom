import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import update_a_daysteward_event_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	if (args.key is None) == (args.batch is None):
		emit_error("Give `--key` for one event, or `--batch` for each Unapproved event of a batch.")
		return 1

	try:
		if args.key is not None:
			events = [
				update_a_daysteward_event_py_module.update_event(args.key, changes=args.changes)
			]
		else:
			events = update_a_daysteward_event_py_module.update_batch(
				args.batch, changes=args.changes
			)
	except ValueError as exc:
		emit_error(str(exc))
		return 1

	emit_json({"events": events})
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
