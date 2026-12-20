import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import artifact_history_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		if args.preserve:
			if args.restore is not None:
				raise ValueError("pass only one of --preserve and --restore")
			committed = artifact_history_py_module.preserve(args.path)
			emit_json({"preserved": args.path, "committed": committed})
			return 0
		if args.restore is None:
			emit_json({"path": args.path, "history": artifact_history_py_module.log(args.path)})
			return 0
		committed = artifact_history_py_module.restore(args.path, commit=args.restore)
		emit_json({"restored": args.path, "from": args.restore, "committed": committed})
		return 0
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
