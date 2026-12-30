import json
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap
import py_lib_py_module


_PATH_MAP = ".cache/tsconfig.paths.json"


def tsconfig_paths(paths: Iterable[str]) -> dict[str, str]:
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

	aliases = {name: ["../" + modules[name]] for name in sorted(modules)}
	return {_PATH_MAP: json.dumps({"compilerOptions": {"paths": aliases}}, indent=2) + "\n"}


def write_tsconfig_paths(root: Path, *, paths: Iterable[str]) -> None:
	path = root / _PATH_MAP
	data = tsconfig_paths(paths)[_PATH_MAP].encode("utf-8")
	if path.is_file() and path.read_bytes() == data:
		return

	# The editor can read the map during a refresh. Replace it in one step.
	path.parent.mkdir(parents=True, exist_ok=True)
	with TemporaryDirectory(dir=path.parent) as folder:
		ready = Path(folder) / path.name
		ready.write_bytes(data)
		ready.replace(path)
