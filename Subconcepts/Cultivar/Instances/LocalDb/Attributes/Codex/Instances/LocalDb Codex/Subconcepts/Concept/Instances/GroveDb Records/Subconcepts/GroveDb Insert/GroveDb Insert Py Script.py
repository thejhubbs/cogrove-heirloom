import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import grovedb_insert_py_module

def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		new_id = grovedb_insert_py_module.insert(
			database_table=args.database_table,
			row_dict=args.record,
		)
		emit_json({"id": new_id})
		return 0

	except ValueError as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
