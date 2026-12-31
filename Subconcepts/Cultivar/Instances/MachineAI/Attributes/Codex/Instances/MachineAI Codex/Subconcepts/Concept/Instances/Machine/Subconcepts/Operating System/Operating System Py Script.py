import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import operating_system_py_module


def main(argv: list[str] | None = None) -> int:
	pycli_parser(file=__file__, argv=argv)
	try:
		emit_json({"detected": operating_system_py_module.detected_systems()})
		return 0
	except Exception as exc:  # noqa: BLE001 - setup must report a repository it cannot read
		emit_error(f"Could not detect the operating system. {exc}")
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
