import json
import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import grovehost_program_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		arguments = json.loads(args.arguments)
		if not isinstance(arguments, list) or not all(isinstance(arg, str) for arg in arguments):
			raise ValueError("Expected the service arguments as a JSON list of strings")
		grovehost_program_py_module.serve(service=args.service, arguments=arguments, port=args.port)
		return 0
	except (ValueError, OSError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
