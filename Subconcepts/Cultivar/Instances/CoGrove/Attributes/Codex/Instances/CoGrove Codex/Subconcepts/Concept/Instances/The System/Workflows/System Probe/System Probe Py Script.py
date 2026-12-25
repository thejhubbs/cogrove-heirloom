import sys

import py_bootstrap
import sync_probe_caches_py_module
from py_lib_py_module import emit_json, emit_error, run_main
from py_script_wrapper_py_module import pycli_parser
import system_probe_py_module


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)

	try:
		records = None
		if args.refresh_ts_paths:
			if not args.on_disk:
				raise ValueError("--refresh-ts-paths needs --on-disk to follow the editor's saved files")
			records = system_probe_py_module.scan_system_probe_records(on_disk=True, include_text=args.read == "text")
			sync_probe_caches_py_module.write_tsconfig_paths(
				py_bootstrap.GROVE_FOLDER_ROOT, paths=(record["path"] for record in records),
			)
		result = system_probe_py_module.probe_system(
			system_probe_records=records,
			cultivar=args.cultivar,
			facet=args.facet,
			concept_kind=args.concept_kind,
			parent_concept=args.parent_concept,
			name_glob=args.name_glob,
			filetype=args.filetype,
			on_disk=args.on_disk,
			read=args.read,
		)
		emit_json(result)
		return 0
	except (OSError, ValueError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1


if __name__ == "__main__":
	sys.exit(run_main(main))
