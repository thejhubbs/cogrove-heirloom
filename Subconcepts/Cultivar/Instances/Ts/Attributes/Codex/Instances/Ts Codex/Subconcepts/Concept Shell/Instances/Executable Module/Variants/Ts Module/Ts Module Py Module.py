import json
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap
import py_lib_py_module


def write_tsconfig_paths(root: Path, *, paths: Iterable[str]) -> None:
	# The caller chooses the files. A saved move can change the editor's
	# list while a check still needs the names of its own commit.
	modules: dict[str, str] = {}
	for rel in sorted(paths):
		if not rel.startswith(py_bootstrap.CULTIVAR_INSTANCES + "/") or not rel.endswith(" Ts Module.ts"):
			continue
		name = py_lib_py_module.identifier_from_concept(Path(rel).stem)
		if name in modules:
			raise RuntimeError(f"duplicate Programmatic Name {name!r}: {modules[name]} and {rel}")
		modules[name] = rel

	path = root / ".cache/tsconfig.paths.json"
	aliases = {name: ["../" + modules[name]] for name in sorted(modules)}
	data = (json.dumps({"compilerOptions": {"paths": aliases}}, indent=2) + "\n").encode("utf-8")
	if path.is_file() and path.read_bytes() == data:
		return

	# The editor can read the map during a refresh. Replace it in one step.
	path.parent.mkdir(parents=True, exist_ok=True)
	with TemporaryDirectory(dir=path.parent) as folder:
		ready = Path(folder) / path.name
		ready.write_bytes(data)
		ready.replace(path)
