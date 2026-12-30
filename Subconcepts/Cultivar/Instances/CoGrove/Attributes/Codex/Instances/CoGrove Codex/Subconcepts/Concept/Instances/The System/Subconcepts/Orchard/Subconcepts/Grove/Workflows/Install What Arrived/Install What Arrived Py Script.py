import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import install_what_arrived_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	if args.concepts and args.phase:
		emit_error("Choose --concepts for all steps or --phase for one part of the installation")
		return 1
	if args.concepts or args.phase:
		steps = install_what_arrived_py_module.install_concepts(phase=args.phase)
		emit_json(install_what_arrived_py_module.verdict(steps))
	else:
		emit_json(install_what_arrived_py_module.install_what_arrived())
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))
