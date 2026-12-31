import json
from collections.abc import Iterable
from pathlib import Path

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
	for name, text in tsconfig_paths(paths).items():
		py_lib_py_module.write_whole(root / name, text=text)
