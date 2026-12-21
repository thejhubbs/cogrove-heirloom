import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import sync_daysteward_registerbooks_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		if args.list:
			emit_json({"sources": sync_daysteward_registerbooks_py_module.sources()})
			return 0
		synced = sync_daysteward_registerbooks_py_module.sync_all()
	except (RuntimeError, ValueError) as exc:
		emit_error(str(exc))
		return 1
	emit_json(synced)
	return 0 if synced["ok"] else 1


if __name__ == "__main__":
	sys.exit(run_main(main))
