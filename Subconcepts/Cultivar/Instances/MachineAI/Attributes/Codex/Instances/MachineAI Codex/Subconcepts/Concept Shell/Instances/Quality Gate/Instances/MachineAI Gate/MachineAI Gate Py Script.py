import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import quality_gate_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		payload = quality_gate_py_module.run(tier=args.tier, gate="MachineAI Gate")
	except (RuntimeError, KeyError, ValueError) as exc:
		emit_error(f"MachineAI Gate: {exc}")
		return 1

	emit_json(payload)
	return 0 if payload["ok"] else 1


if __name__ == "__main__":
	sys.exit(run_main(main))
