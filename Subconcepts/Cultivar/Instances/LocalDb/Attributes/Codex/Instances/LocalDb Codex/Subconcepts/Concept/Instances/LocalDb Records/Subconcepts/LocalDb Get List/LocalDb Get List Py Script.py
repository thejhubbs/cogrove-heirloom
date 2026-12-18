import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import localdb_get_list_py_module

def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		rows = localdb_get_list_py_module.get_list(
			database_table=args.database_table,
			filter=args.filter,
			limit=args.limit,
			offset=args.offset,
			order_by=args.order_by,
			where_sql=args.where_sql,
			where_params=args.where_params,
		)
		emit_json({"rows": rows})
		return 0

	except ValueError as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
