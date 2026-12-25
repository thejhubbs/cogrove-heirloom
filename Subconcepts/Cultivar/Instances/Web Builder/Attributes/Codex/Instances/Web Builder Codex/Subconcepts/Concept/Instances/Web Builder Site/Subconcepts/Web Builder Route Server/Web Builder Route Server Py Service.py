import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, run_main
import web_builder_route_server_py_module


def main(argv: list[str] | None = None) -> int:
	# Each child that `@Web Builder Route Server` forks runs this file again
	# before its route, so what only a start needs is imported here, where no
	# child reaches it.
	from py_script_wrapper_py_module import pycli_parser

	args = pycli_parser(file=__file__, argv=argv)
	try:
		web_builder_route_server_py_module.serve(web_builder_site=args.web_builder_site, port=args.port, socket_path=args.socket)
		return 0
	except ValueError as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
