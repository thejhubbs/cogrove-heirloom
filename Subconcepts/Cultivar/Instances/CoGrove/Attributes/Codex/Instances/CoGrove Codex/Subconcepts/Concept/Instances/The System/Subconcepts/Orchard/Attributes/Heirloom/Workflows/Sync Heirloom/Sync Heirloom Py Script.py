import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import sync_heirloom_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)

	try:
		result = sync_heirloom_py_module.sync_heirloom()
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1

	if result["ok"]:
		emit_json(result)
		return 0
	emit_json({"error": result["reason"], **result})
	return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
