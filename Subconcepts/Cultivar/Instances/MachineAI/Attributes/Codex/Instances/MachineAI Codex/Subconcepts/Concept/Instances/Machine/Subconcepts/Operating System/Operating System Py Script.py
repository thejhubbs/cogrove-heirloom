import sys

import py_bootstrap  # noqa: F401
from py_lib_py_module import emit_error, emit_json, run_main
from py_script_wrapper_py_module import pycli_parser
import operating_system_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	try:
		if args.detect:
			emit_json({"detected": operating_system_py_module.detected_systems()})
		else:
			emit_json(operating_system_py_module.file_artifacts())
		return 0
	except Exception as exc:  # noqa: BLE001 - setup must report a broken template or a repository it cannot read
		if args.detect:
			emit_error(f"Could not detect the operating system. {exc}")
		else:
			emit_error(f"Could not file the operating system. Check git ls-files and the templates, then retry. {exc}")
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
