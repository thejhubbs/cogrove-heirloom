import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import check_for_forbidden_words_py_module
import grove_version_control_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		result = grove_version_control_py_module.commit(
			message=args.message,
			paths=args.paths,
		)
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1
	# `@Check for Forbidden Words - Where It Runs`. The commit stands
	# whatever the check does, so a check that fails is told on stderr.
	try:
		forbidden_words = check_for_forbidden_words_py_module.check_for_forbidden_words(
			args.paths, commit=result["committed"]
		)
	except Exception as exc:
		print(f"Check for Forbidden Words failed: {type(exc).__name__}: {exc}", file=sys.stderr)
		forbidden_words = []
	if forbidden_words:
		result["forbidden_words"] = forbidden_words
	emit_json(result)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
