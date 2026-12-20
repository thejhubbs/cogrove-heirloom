import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, grove_path, run_main
from py_script_wrapper_py_module import pycli_parser
from prepare_an_agent_py_module import prepare_an_agent, write_bundle


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)

	try:
		path = write_bundle(prepare_an_agent(), prefix="prepare-an-agent-")
		emit_json({"bundle_path": grove_path(path)})
		return 0
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
