import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, grove_path, run_main
from py_script_wrapper_py_module import pycli_parser
from start_a_session_py_module import collect_problems, start_a_session
from prepare_an_agent_py_module import write_bundle


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	if args.problems:
		emit_json({"problems": collect_problems()})
		return 0

	try:
		path = write_bundle(start_a_session(), prefix="start-a-session-")
		emit_json({"bundle_path": grove_path(path)})
		return 0
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
