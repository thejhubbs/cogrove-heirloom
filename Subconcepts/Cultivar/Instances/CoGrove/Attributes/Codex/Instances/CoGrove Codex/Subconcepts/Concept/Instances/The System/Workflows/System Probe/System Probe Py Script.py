import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import system_probe_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		result = system_probe_py_module.probe_system(
			cultivar=args.cultivar,
			facet=args.facet,
			concept_kind=args.concept_kind,
			parent_concept=args.parent_concept,
			name_glob=args.name_glob,
			filetype=args.filetype,
			on_disk=args.on_disk,
		)
		emit_json(result)
		return 0
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
