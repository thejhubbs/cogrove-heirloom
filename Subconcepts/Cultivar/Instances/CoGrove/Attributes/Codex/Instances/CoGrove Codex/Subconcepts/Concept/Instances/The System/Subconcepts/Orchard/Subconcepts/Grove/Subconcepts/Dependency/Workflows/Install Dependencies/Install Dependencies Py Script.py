import sys
from pathlib import Path

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import dependency_py_module
import install_dependencies_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	if args.check and args.resolve is not None:
		emit_error("Choose --check or --resolve. Inspection never changes package choices.")
		return 1
	try:
		if args.check:
			result = dependency_py_module.inspect()
		elif args.resolve is None:
			result = install_dependencies_py_module.install()
			result["check"] = dependency_py_module.inspect()
		else:
			result = install_dependencies_py_module.resolve(packages=args.resolve)
	except install_dependencies_py_module.NeedsBasePython:
		import py_py_module

		# The run under the base Python rebuilds `.venv` and does the rest.
		return py_py_module.rerun_with_base_python(Path(__file__))
	except install_dependencies_py_module.InstallDependenciesError as exc:
		emit_error(str(exc))
		return 1
	except Exception as exc:
		emit_error(f"{type(exc).__name__}: {exc}")
		return 1
	emit_json(result)
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
