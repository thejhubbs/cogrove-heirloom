import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import review_a_system_term_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	if args.survey:
		emit_json(review_a_system_term_py_module.survey(limit=args.rows))
		return 0
	if not args.system_term:
		emit_error("give --system-term, or --survey")
		return 1
	emit_json(review_a_system_term_py_module.review(
		args.system_term,
		places=args.place,
		batch_target=args.batches,
	))
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
