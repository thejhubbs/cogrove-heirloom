import sys

import py_bootstrap  # noqa: F401
from operating_system_py_module import OperatingSystemError
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import local_cron_switch_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	if args.state not in (None, "on", "off"):
		emit_error(f"state must be `on` or `off`, not {args.state!r}.")
		return 1

	try:
		if args.state is None:
			emit_json(local_cron_switch_py_module.switch_state())
		else:
			emit_json(local_cron_switch_py_module.set_switch(on=args.state == "on"))
		return 0
	except (ValueError, OperatingSystemError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
