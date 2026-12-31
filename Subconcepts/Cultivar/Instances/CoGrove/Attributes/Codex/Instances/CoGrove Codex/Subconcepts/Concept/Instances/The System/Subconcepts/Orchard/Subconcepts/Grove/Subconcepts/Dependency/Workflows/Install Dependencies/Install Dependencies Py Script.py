import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import dependency_py_module
import install_dependencies_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	if args.check and args.resolve is not None:
		emit_error("Choose --check or --resolve. An inspection writes nothing.")
		return 1
	try:
		if args.check:
			result = dependency_py_module.inspect()
		elif args.resolve is None:
			result = install_dependencies_py_module.install()
		else:
			result = install_dependencies_py_module.resolve(choice=args.resolve)
	except (OSError, ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1
	emit_json(result)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
