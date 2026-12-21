import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import artifact_history_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		if sum(bool(flag) for flag in (args.read, args.list, args.check, args.restore)) > 1:
			raise ValueError("Choose one operation")
		if args.commit is not None and not (args.read or args.list):
			raise ValueError("Use --commit with --read or --list")
		if args.list:
			if args.path:
				raise ValueError("Use --list without --path")
			view = artifact_history_py_module.snapshot(commit=args.commit)
			emit_json({"paths": view.paths(), "committed": view.commit})
			return 0
		if not args.path:
			raise ValueError("Supply --path for this operation")
		if args.read:
			view = artifact_history_py_module.snapshot(commit=args.commit)
			emit_json({"path": args.path, "text": view.read_text(args.path), "committed": view.commit})
			return 0
		if args.check:
			artifact_history_py_module.check_clean([args.path])
			emit_json({"clean": args.path})
			return 0
		if args.restore is None:
			emit_json({"path": args.path, "history": artifact_history_py_module.log(args.path)})
			return 0
		committed = artifact_history_py_module.restore(args.path, commit=args.restore)
		emit_json({"restored": args.path, "from": args.restore, "committed": committed})
		return 0
	except (ValueError, RuntimeError, OSError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
