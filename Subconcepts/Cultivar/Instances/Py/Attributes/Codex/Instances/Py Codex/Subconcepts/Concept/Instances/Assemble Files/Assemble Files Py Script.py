import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, git_listed_set, run_main
from py_script_wrapper_py_module import pycli_parser
import assemble_files_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		emit_json(
			assemble_files_py_module.assemble(
				inputs=args.input,
				git_set=git_listed_set(),
				strategy=args.key,
				ext_filter=args.ext,
				default_deep=args.deep,
			)
		)
		return 0
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
