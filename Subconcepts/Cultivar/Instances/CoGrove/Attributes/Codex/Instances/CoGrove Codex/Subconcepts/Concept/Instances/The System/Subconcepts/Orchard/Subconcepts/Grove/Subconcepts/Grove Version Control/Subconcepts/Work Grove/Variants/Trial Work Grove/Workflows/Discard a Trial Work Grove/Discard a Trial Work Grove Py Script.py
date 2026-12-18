import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import discard_a_trial_work_grove_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		result = discard_a_trial_work_grove_py_module.discard(args.name)
	except (RuntimeError, OSError) as exc:
		emit_error(str(exc))
		return 1

	if result["ok"]:
		emit_json(result)
		return 0
	emit_json({"error": result["reason"], **result})
	return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
