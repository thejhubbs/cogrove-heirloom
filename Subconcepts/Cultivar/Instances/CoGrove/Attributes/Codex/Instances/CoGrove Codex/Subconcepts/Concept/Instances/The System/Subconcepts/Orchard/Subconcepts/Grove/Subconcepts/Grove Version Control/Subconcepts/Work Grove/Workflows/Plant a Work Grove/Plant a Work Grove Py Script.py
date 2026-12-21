import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import plant_a_work_grove_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		if args.refresh_artifacts:
			if args.trial:
				raise ValueError("Choose either --trial or --refresh-artifacts.")
			emit_json(plant_a_work_grove_py_module.refresh_artifacts(args.name))
		else:
			emit_json(plant_a_work_grove_py_module.plant(args.name, trial=args.trial))
		return 0
	except (RuntimeError, OSError, ValueError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
