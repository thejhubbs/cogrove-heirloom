import sys
from pathlib import Path

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import sync_a_grove_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	chosen = args.preview + args.open + args.conclude + args.abort + (args.planted_from is not None)
	if chosen > 1:
		emit_error("pass one of --preview, --open, --conclude, --abort and --planted-from")
		return 1
	reviewed = None
	if args.reviewed_head is not None or args.reviewed_commit is not None:
		if args.reviewed_head is None or args.reviewed_commit is None or (chosen and not args.open):
			emit_error("pass --reviewed-head and --reviewed-commit together for a merge, with or without --open")
			return 1
		reviewed = (args.reviewed_head, args.reviewed_commit)
	folder = None if args.folder is None else Path(args.folder)
	try:
		if args.preview:
			result = sync_a_grove_py_module.preview_sync(folder=folder, source=args.source)
		elif args.conclude:
			result = sync_a_grove_py_module.conclude_sync(folder=folder)
		elif args.abort:
			result = sync_a_grove_py_module.abort_sync(folder=folder)
		elif args.planted_from is not None:
			result = sync_a_grove_py_module.join_histories(args.planted_from, folder=folder, source=args.source)
		else:
			result = sync_a_grove_py_module.sync_a_grove(
				folder=folder, source=args.source, open_merge=args.open, reviewed=reviewed
			)
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1

	if result["ok"]:
		emit_json(result)
		return 0
	emit_json({"error": result["reason"], **result})
	return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
