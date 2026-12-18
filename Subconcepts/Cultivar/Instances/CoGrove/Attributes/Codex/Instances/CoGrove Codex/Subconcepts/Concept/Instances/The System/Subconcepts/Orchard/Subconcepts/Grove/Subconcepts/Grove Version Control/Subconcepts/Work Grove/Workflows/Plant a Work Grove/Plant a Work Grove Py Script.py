import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import plant_a_work_grove_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		emit_json(plant_a_work_grove_py_module.plant(args.name, trial=args.trial))
		return 0
	except plant_a_work_grove_py_module.PlantAWorkGroveError as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
