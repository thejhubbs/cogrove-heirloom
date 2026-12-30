import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import install_dependencies_py_module
import py_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		with install_dependencies_py_module.using_packages(packages=py_py_module.PACKAGES):
			import daysteward_feed_source_py_module

			read = daysteward_feed_source_py_module.read_feed(args.source, days=args.days, commit=args.commit)
	except (OSError, RuntimeError, ValueError) as exc:
		emit_error(str(exc))
		return 1

	emit_json(read)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
