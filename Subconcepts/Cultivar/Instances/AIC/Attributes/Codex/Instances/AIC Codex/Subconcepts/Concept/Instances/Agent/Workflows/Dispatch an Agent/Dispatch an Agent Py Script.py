import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import dispatch_an_agent_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		result = dispatch_an_agent_py_module.dispatch_an_agent(
			concept=args.concept,
			arguments=args.arguments,
			tier=args.tier,
			preference=args.preference,
			timeout=args.timeout,
		)
		emit_json(result)
		return 0 if result["ok"] else 1
	except (ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
