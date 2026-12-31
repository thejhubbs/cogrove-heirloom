import json
from collections.abc import Iterable
from pathlib import Path

import py_bootstrap

import dependency_py_module
import py_lib_py_module


PATH_MAP = ".cache/tsconfig.paths.json"


def tsconfig_paths(paths: Iterable[str]) -> str:
	# The caller chooses the files. A saved move can change the editor's
	# list while a check still needs the names of its own commit.
	modules: dict[str, str] = {}
	for rel in sorted(paths):
		if not rel.startswith(py_bootstrap.CULTIVAR_INSTANCES + "/") or not rel.endswith(" Ts Module.ts"):
			continue
		name = py_lib_py_module.identifier_from_concept(Path(rel).stem)
		if name in modules:
			why = f"duplicate Programmatic Name {name!r}: {modules[name]} and {rel}"
			raise dependency_py_module.DeclarationError([(rel, None, why)])
		modules[name] = rel

	aliases = {name: ["../" + modules[name]] for name in sorted(modules)}
	return json.dumps({"compilerOptions": {"paths": aliases}}, indent=2) + "\n"


def write_tsconfig_paths(root: Path, *, paths: Iterable[str]) -> None:
	py_lib_py_module.write_whole(root / PATH_MAP, text=tsconfig_paths(paths))
