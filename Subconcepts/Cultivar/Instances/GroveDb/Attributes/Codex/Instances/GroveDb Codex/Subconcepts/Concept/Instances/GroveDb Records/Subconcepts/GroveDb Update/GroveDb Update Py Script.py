import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import grovedb_update_py_module

def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		grovedb_update_py_module.update(
			database_table=args.database_table,
			id=args.id,
			row_dict=args.record,
		)
		emit_json({"status": "ok"})
		return 0

	except ValueError as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
